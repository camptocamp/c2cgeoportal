# Copyright (c) 2011-2026, Camptocamp SA
# All rights reserved.

# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:

# 1. Redistributions of source code must retain the above copyright notice, this
#    list of conditions and the following disclaimer.
# 2. Redistributions in binary form must reproduce the above copyright notice,
#    this list of conditions and the following disclaimer in the documentation
#    and/or other materials provided with the distribution.

# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND
# ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
# WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
# DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE LIABLE FOR
# ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES
# (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES;
# LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND
# ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
# (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
# SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

# The views and conclusions contained in the software and documentation are those
# of the authors and should not be interpreted as representing official policies,
# either expressed or implied, of the FreeBSD Project.


import json
import logging
import secrets
import string
import sys
import urllib.parse
from typing import Any

import pkce
import pyotp
import pyramid.request
import pyramid.response
import simple_openid_connect.client
from pyramid.httpexceptions import (
    HTTPBadRequest,
    HTTPException,
    HTTPForbidden,
    HTTPFound,
    HTTPInternalServerError,
    HTTPUnauthorized,
    exception_response,
)
from pyramid.response import Response
from pyramid.security import forget, remember
from pyramid.view import forbidden_view_config, view_config
from sqlalchemy.orm.exc import NoResultFound  # type: ignore[attr-defined]
from webob.cookies import make_cookie

import c2cgeoportal_commons.lib.url
from c2cgeoportal_commons import models
from c2cgeoportal_commons.lib.email_ import send_email_config
from c2cgeoportal_commons.models import static
from c2cgeoportal_geoportal import error_handler, is_allowed_url, is_valid_referrer
from c2cgeoportal_geoportal.lib import get_setting, is_intranet, oauth2, oidc
from c2cgeoportal_geoportal.lib.common_headers import Cache, set_common_headers
from c2cgeoportal_geoportal.lib.functionality import get_functionality

_LOG = logging.getLogger(__name__)


class Login:
    """
    All the login, logout, oauth2, user information views.

    Also manage the 2fa.
    """

    def __init__(self, request: pyramid.request.Request) -> None:
        self.request = request
        self.settings = request.registry.settings
        self.lang = request.locale_name

        self.authentication_settings = self.settings.get("authentication", {})

        self.two_factor_auth = self.authentication_settings.get("two_factor", False)
        self.two_factor_issuer_name = self.authentication_settings.get("two_factor_issuer_name")

    def _functionality(self) -> dict[str, list[str | int | float | bool | list[Any] | dict[str, Any]]]:
        functionality = {}

        for func_ in get_setting(self.settings, ("functionalities", "available_in_templates"), []):
            functionality[func_] = get_functionality(func_, self.request, is_intranet(self.request))
        return functionality

    def _referrer_log(self) -> None:
        if not hasattr(self.request, "is_valid_referer"):
            self.request.is_valid_referer = is_valid_referrer(self.request)
        if not self.request.is_valid_referer:
            _LOG.info("Invalid referrer for %s: %s", self.request.path_qs, repr(self.request.referrer))

    @forbidden_view_config(renderer="login.html")  # type: ignore[untyped-decorator]
    def loginform403(self) -> dict[str, Any] | pyramid.response.Response:
        try:
            return self._loginform403()
        except HTTPException as exception:
            # This view is itself an exception view, an exception raised here, like a 401
            # raised during the resolution of the user, would escape the exception handlers
            # and return without the CORS and common headers; the error handler is called
            # directly to also get its authentication challenge when the exception has none
            return self._vary_login_detection(error_handler(exception, self.request))

    def _loginform403(self) -> dict[str, Any] | pyramid.response.Response:
        """Build the response of the forbidden view."""
        # The exception view machinery stores the handled exception on the request; a 403
        # with a challenge comes from the resolution of the user, like the `insufficient_scope`
        # error of the identity provider, and must keep its status and challenge, the
        # resolution itself is no more available here as it was cached as no user
        original_exception = self.request.exception if hasattr(self.request, "exception") else None
        if isinstance(original_exception, HTTPForbidden) and "WWW-Authenticate" in original_exception.headers:
            return self._vary_login_detection(
                set_common_headers(self.request, "error", Cache.PRIVATE_NO, original_exception)
            )

        if self.request.authenticated_userid is not None:
            # The user is identified by its session cookie but doesn't have the permission,
            # a 401 would incorrectly ask the client to authenticate again. The lookup of the
            # authenticated user id can also raise an exception as it resolves the user
            return self._vary_login_detection(
                set_common_headers(self.request, "error", Cache.PRIVATE_NO, HTTPForbidden())
            )

        if self.authentication_settings.get("openid_connect", {}).get("enabled", False):
            # Only a user resolved from a Bearer token can give an identified user here, the
            # cookie users have an authenticated user id, and the unauthenticated user id of
            # the Basic authentication is set even with a rejected password, so the
            # resolution must be limited to the Bearer requests
            authorization: str = self.request.headers.get("Authorization", "")
            if authorization.lower().startswith("bearer ") and self.request.user is not None:
                # The user is identified by its Bearer token but doesn't have the permission,
                # a 401 would incorrectly ask the client to authenticate again
                return self._vary_login_detection(
                    set_common_headers(self.request, "error", Cache.PRIVATE_NO, HTTPForbidden())
                )

            if self._is_xhr():
                # A fetch/XHR request cannot use the redirect to the identity provider: the
                # browser follows it to the external IdP and fails with an opaque network error
                # (the client then cannot detect that the user is not logged in). Native Bearer
                # clients, like QGIS, cannot use an HTML login at all. Respond with a real 401
                # and the CORS headers instead. The invalid_token challenge is added by the
                # user resolution when it effectively rejects a Bearer token, here the token
                # cannot be distinguished from an invalid referrer.
                # A client that tried the Basic scheme must be able to prompt for new
                # credentials only when this scheme is enabled, the others get the Bearer
                # challenge, an other one would trigger a useless browser credentials prompt
                basicauth_enabled: bool = self.request.registry.settings.get(
                    "basicauth", "False"
                ).lower() in ("true", "yes", "1")
                challenge = (
                    'Basic realm="Access to the application"'
                    if basicauth_enabled and authorization.lower().startswith("basic ")
                    else "Bearer"
                )
                return self._vary_login_detection(
                    set_common_headers(
                        self.request,
                        "error",
                        Cache.PRIVATE_NO,
                        HTTPUnauthorized(
                            "See server logs for details",
                            headers=[("WWW-Authenticate", challenge)],
                        ),
                    )
                )
            return self._vary_login_detection(
                set_common_headers(
                    self.request,
                    "login",
                    Cache.PRIVATE_NO,
                    HTTPFound(
                        location=self.request.route_url("oidc_login", _query={"came_from": self._came_from()})
                    ),
                )
            )

        set_common_headers(self.request, "login", Cache.PRIVATE_NO)

        return {
            "lang": self.lang,
            "login_params": {"came_from": self._came_from()},
            "two_fa": self.two_factor_auth,
        }

    def _vary_login_detection(self, response: pyramid.response.Response) -> pyramid.response.Response:
        """
        Add the headers used to distinguish a fetch/XHR request from a navigation to the Vary.

        Without them, the cached redirect of a navigation could be served to a subsequent
        XMLHttpRequest, reproducing the CORS failure that the 401 response avoids. The
        resolution of the user also depends on the referrer, which then has to vary too.
        """
        response.vary = *(response.vary or ()), "Sec-Fetch-Mode", "X-Requested-With", "Accept", "Referer"
        return response

    def _is_xhr(self) -> bool:
        """Tell whether the request is a fetch/XHR/Bearer client request and not a navigation."""
        sec_fetch_mode: str | None = self.request.headers.get("Sec-Fetch-Mode")
        if sec_fetch_mode is not None:
            return sec_fetch_mode != "navigate"
        # Android WebViews add the application package name to the X-Requested-With header of
        # their ordinary navigations, only the XMLHttpRequest value identifies an XHR request
        x_requested_with: str = self.request.headers.get("X-Requested-With", "")
        if x_requested_with.lower() == "xmlhttprequest":
            return True
        authorization: str = self.request.headers.get("Authorization", "")
        if authorization.lower().startswith("bearer "):
            return True
        # Clients without the Fetch Metadata request headers, like on some old browsers: a
        # navigation accepts text/html, the XMLHttpRequest and fetch requests used by the
        # applications don't, a request that accepts text/html is then still redirected to the
        # login. But a link navigation never sends an Origin header while a cross-origin fetch
        # does, and HTML form submissions are limited to the GET and POST methods with a form
        # content type, so a cross-origin GET or a cross-origin POST that is not a form
        # submission is a fetch request even when it accepts text/html
        if not self._accepts_html():
            return True
        if "Origin" not in self.request.headers:
            return False
        if self.request.method == "POST":
            content_type: str = self.request.headers.get("Content-Type", "")
            # Compare the exact media type, without the parameters, `text/plain+json` is not
            # the `text/plain` form encoding, and a fetch request with a string body sends
            # `text/plain` with a charset parameter, the HTML form encoding being bare. The
            # URL-encoded form encoding is bare too, `fetch` adds a charset to a URLSearchParams
            # body, while the multipart form always has its boundary parameter
            media_type = content_type.partition(";")[0].strip().lower()
            if media_type in ("text/plain", "application/x-www-form-urlencoded"):
                return ";" in content_type
            return media_type != "multipart/form-data"
        return True

    def _accepts_html(self) -> bool:
        """Tell whether the request Accept header effectively accepts the text/html media type."""
        for media_range in self.request.headers.get("Accept", "").split(","):
            media_type, _, parameters = media_range.partition(";")
            if media_type.strip().lower() != "text/html":
                continue
            for parameter in parameters.split(";"):
                name, _, value = parameter.partition("=")
                if name.strip().lower() != "q":
                    continue
                try:
                    # A media range with an explicitly rejected quality is not accepted
                    return float(value) > 0
                except ValueError:
                    # Malformed quality value, keep the default of accepting the media type
                    return True
            return True
        return False

    def _came_from(self) -> str:
        """Build the ``came_from`` login parameter from the current request."""
        query_string = urllib.parse.urlencode(self.request.GET)
        return f"{self.request.path}?{query_string}" if query_string else self.request.path

    @view_config(route_name="loginform", renderer="login.html")  # type: ignore[untyped-decorator]
    def loginform(self) -> dict[str, Any]:
        if self.authentication_settings.get("openid_connect", {}).get("enabled", False):
            raise HTTPBadRequest("View disabled by OpenID Connect")

        set_common_headers(self.request, "login", Cache.PUBLIC)

        return {
            "lang": self.lang,
            "login_params": {"came_from": self.request.params.get("came_from") or "/"},
            "two_fa": self.two_factor_auth,
        }

    @staticmethod
    def _validate_2fa_totp(user: static.User, otp: str) -> bool:
        return bool(pyotp.TOTP(user.tech_data.get("2fa_totp_secret", "")).verify(otp))

    @view_config(route_name="login")  # type: ignore[untyped-decorator]
    def login(self) -> pyramid.response.Response:
        assert models.DBSession is not None
        if self.authentication_settings.get("openid_connect", {}).get("enabled", False):
            raise HTTPBadRequest("View disabled by OpenID Connect")

        self._referrer_log()

        login = self.request.POST.get("login")
        password = self.request.POST.get("password")
        if login is None or password is None:
            raise HTTPBadRequest("'login' and 'password' should be available in request params.")
        username = self.request.registry.validate_user(self.request, login, password)
        user: static.User | None
        if username is not None:
            user = models.DBSession.query(static.User).filter(static.User.username == username).one()
            if self.two_factor_auth:
                if "2fa_totp_secret" not in user.tech_data:
                    user.is_password_changed = False
                if not user.is_password_changed:
                    user.tech_data["2fa_totp_secret"] = pyotp.random_base32()
                    if self.request.GET.get("type") == "oauth2":
                        raise HTTPFound(location=self.request.route_url("notlogin"))
                    return set_common_headers(
                        self.request,
                        "login",
                        Cache.PRIVATE_NO,
                        response=Response(
                            json.dumps(
                                {
                                    "username": user.username,
                                    "is_password_changed": False,  # nosec
                                    "two_factor_enable": self.two_factor_auth,
                                    "two_factor_totp_secret": user.tech_data["2fa_totp_secret"],
                                    "otp_uri": pyotp.TOTP(user.tech_data["2fa_totp_secret"]).provisioning_uri(
                                        user.email,
                                        issuer_name=self.two_factor_issuer_name,
                                    ),
                                },
                            ),
                            headers=(("Content-Type", "text/json"),),
                        ),
                    )
                otp = self.request.POST.get("otp")
                if otp is None:
                    raise HTTPBadRequest("The second factor is missing.")
                if not self._validate_2fa_totp(user, otp):
                    _LOG.info("The second factor is wrong for user '%s'.", user.username)
                    raise HTTPUnauthorized("See server logs for details")
            user.update_last_login()
            user.tech_data["consecutive_failed"] = "0"

            if not user.is_password_changed:
                if self.request.GET.get("type") == "oauth2":
                    raise HTTPFound(location=self.request.route_url("notlogin"))
                return set_common_headers(
                    self.request,
                    "login",
                    Cache.PRIVATE_NO,
                    response=Response(
                        json.dumps(
                            {
                                "username": user.username,
                                "is_password_changed": False,  # nosec
                                "two_factor_enable": self.two_factor_auth,
                            },
                        ),
                        headers=(("Content-Type", "text/json"),),
                    ),
                )

            _LOG.info("User '%s' logged in.", username)
            if self.request.GET.get("type") == "oauth2":
                self._oauth2_login(user)

            headers = remember(self.request, username)

            came_from = self._resolve_came_from()
            if came_from:
                return HTTPFound(location=came_from, headers=headers)

            headers.append(("Content-Type", "text/json"))
            return set_common_headers(
                self.request,
                "login",
                Cache.PRIVATE_NO,
                response=Response(json.dumps(self._user(self.request.get_user(username))), headers=headers),
            )
        user = models.DBSession.query(static.User).filter(static.User.username == login).one_or_none()
        if user and not user.deactivated:
            if "consecutive_failed" not in user.tech_data:
                user.tech_data["consecutive_failed"] = "0"
            user.tech_data["consecutive_failed"] = str(int(user.tech_data["consecutive_failed"]) + 1)
            if int(user.tech_data["consecutive_failed"]) >= self.request.registry.settings.get(
                "authentication",
                {},
            ).get("max_consecutive_failures", sys.maxsize):
                user.deactivated = True
                user.tech_data["consecutive_failed"] = "0"

        if hasattr(self.request, "tm"):
            self.request.tm.commit()
        raise HTTPUnauthorized("See server logs for details")

    def _oauth2_login(self, user: static.User) -> pyramid.response.Response:
        self.request.user_ = user
        _LOG.debug(
            "Call OAuth create_authorization_response with:\nurl: %s\nmethod: %s\nbody:\n%s",
            self.request.current_route_url(_query=self.request.GET),
            self.request.method,
            self.request.body,
        )
        headers, body, status = oauth2.get_oauth_client(
            self.request.registry.settings,
        ).create_authorization_response(
            self.request.current_route_url(_query=self.request.GET),
            self.request.method,
            self.request.body,
            self.request.headers,
        )
        if hasattr(self.request, "tm"):
            self.request.tm.commit()
        _LOG.debug("OAuth create_authorization_response return\nstatus: %s\nbody:\n%s", status, body)

        location = headers.get("Location")
        location_hostname = urllib.parse.urlparse(location).hostname
        allowed_hosts = self.request.registry.settings.get("authentication", {}).get("allowed_hosts", [])
        location_hostname, ok = is_allowed_url(self.request, location, allowed_hosts)
        if not ok:
            message = (
                f"Invalid location hostname '{location_hostname}', "
                f"is not the current host '{self.request.host}' "
                f"or part of allowed_hosts: {', '.join(allowed_hosts)}"
            )
            _LOG.error(message)
            return HTTPBadRequest(message)

        if status == 302:
            raise HTTPFound(location=location)
        if status != 200:
            if body:
                raise exception_response(status, details=body)
            raise exception_response(status)
        return set_common_headers(
            self.request,
            "login",
            Cache.PRIVATE_NO,
            response=Response(body, headers=headers.items()),
        )

    def _resolve_came_from(self) -> str | None:
        """Resolve and validate the ``came_from`` request parameter."""
        came_from: str | None = self.request.params.get("came_from")
        if not came_from:
            return None
        if not came_from.startswith("/"):
            allowed_hosts = self.request.registry.settings.get("authorized_referers", [])
            came_from_hostname, ok = is_allowed_url(self.request, came_from, allowed_hosts)
            if not ok:
                message = (
                    f"Invalid hostname '{came_from_hostname}' in 'came_from' parameter, "
                    f"is not the current host '{self.request.host}' "
                    f"or part of allowed hosts: {', '.join(allowed_hosts)}"
                )
                _LOG.debug(message)
                raise HTTPBadRequest(message)
        return came_from

    def _resolve_logout_url(
        self,
        logout_url: str,
        came_from: str | None,
        client: simple_openid_connect.client.OpenidClient | None,
    ) -> str:
        """Replace the placeholders of the configured ``logout_url``."""
        formatter = string.Formatter()
        placeholder_names = {name for _, name, _, _ in formatter.parse(logout_url) if name is not None}
        if not placeholder_names:
            return logout_url

        values: dict[str, str] = {}
        if came_from is None:
            redirect_url = self.request.route_url("base")
        elif came_from.startswith("/"):
            # Some SSO, like Keycloak, require an absolute URL.
            redirect_url = urllib.parse.urljoin(self.request.host_url, came_from)
        else:
            redirect_url = came_from
        values["came_from"] = urllib.parse.quote(redirect_url, safe="")
        client_id = self.authentication_settings.get("openid_connect", {}).get("client_id")
        if client_id is not None:
            values["client_id"] = urllib.parse.quote(str(client_id), safe="")
        values["ui_locales"] = self.lang
        if client is not None:
            end_session_endpoint = client.provider_config.end_session_endpoint
            if end_session_endpoint is not None:
                values["end_session_endpoint"] = end_session_endpoint
            id_token = self.request.cookies.get("id_token")
            if id_token is not None:
                values["id_token_hint"] = urllib.parse.quote(id_token, safe="")

        unavailable = sorted(placeholder_names - values.keys())
        if unavailable:
            raise HTTPInternalServerError(
                "Unknown or unavailable placeholder(s) in the 'logout_url' configuration value: "
                + ", ".join(unavailable)
            )
        try:
            return formatter.format(logout_url, **values)
        except ValueError as error:
            # For example, when a literal '{' is not escaped as '{{'.
            raise HTTPInternalServerError(
                f"Invalid template in the 'logout_url' configuration value: {error}"
            ) from error

    @view_config(route_name="logout")  # type: ignore[untyped-decorator]
    def logout(self) -> pyramid.response.Response:
        openid_connect = self.authentication_settings.get("openid_connect", {})
        client: simple_openid_connect.client.OpenidClient | None = None
        if openid_connect.get("enabled", False):
            client = oidc.get_oidc_client(self.request, self.request.host)
            if hasattr(client, "revoke_token"):
                access_token = self.request.cookies.get("access_token")
                client.revoke_token(access_token)
                refresh_token = self.request.cookies.get("refresh_token")
                if refresh_token is not None:
                    client.revoke_token(refresh_token)

        headers = forget(self.request)

        if not self.request.user:
            _LOG.info("Logout on non login user.")
            raise HTTPUnauthorized("See server logs for details")

        _LOG.info("User '%s' (%s) logging out.", self.request.user.username, self.request.user.id)

        if openid_connect.get("enabled", False):
            # forget(...) only clears the authentication cookie, also clear the OpenID Connect
            # access, refresh and ID token cookies.
            for cookie_name in ("access_token", "refresh_token", "id_token"):
                if cookie_name in self.request.cookies:
                    cookie = make_cookie(cookie_name, None, domain=self.request.domain)
                    headers.append(("Set-Cookie", cookie))

        logout_url = openid_connect.get("logout_url")
        came_from = self._resolve_came_from()
        if logout_url:
            return HTTPFound(
                location=self._resolve_logout_url(logout_url, came_from, client),
                headers=headers,
            )
        if came_from:
            return HTTPFound(location=came_from, headers=headers)

        headers.append(("Content-Type", "text/json"))
        return set_common_headers(
            self.request,
            "login",
            Cache.PRIVATE_NO,
            response=Response("true", headers=headers),
        )

    def _user(self, user: static.User | None = None) -> dict[str, Any]:
        result = {
            "functionalities": self._functionality(),
            "is_intranet": is_intranet(self.request),
            "login_type": (
                "oidc"
                if self.authentication_settings.get("openid_connect", {}).get("enabled", False)
                else "local"
            ),
        }
        if not self.authentication_settings.get("openid_connect", {}).get("enabled", False):
            result["two_factor_enable"] = self.two_factor_auth

        user = self.request.user if user is None else user
        if user is not None:
            result.update(
                {
                    "username": user.username,
                    "display_name": user.display_name,
                    "email": user.email,
                    "roles": [{"name": r.name, "id": r.id} for r in user.roles],
                },
            )
        return result

    @view_config(route_name="loginuser", renderer="json")  # type: ignore[untyped-decorator]
    def loginuser(self) -> dict[str, Any]:
        _LOG.info("Client IP address: %s", self.request.client_addr)
        set_common_headers(self.request, "login", Cache.PRIVATE_NO)
        return self._user()

    @view_config(route_name="change_password", renderer="json")  # type: ignore[untyped-decorator]
    def change_password(self) -> pyramid.response.Response:
        assert models.DBSession is not None

        if self.authentication_settings.get("openid_connect", {}).get("enabled", False):
            raise HTTPBadRequest("View disabled by OpenID Connect")

        set_common_headers(self.request, "login", Cache.PRIVATE_NO)

        login = self.request.POST.get("login")
        old_password = self.request.POST.get("oldPassword")
        new_password = self.request.POST.get("newPassword")
        new_password_confirm = self.request.POST.get("confirmNewPassword")
        otp = self.request.POST.get("otp")
        if new_password is None or new_password_confirm is None or old_password is None:
            raise HTTPBadRequest(
                "'oldPassword', 'newPassword' and 'confirmNewPassword' should be available in request params.",
            )
        if self.two_factor_auth and otp is None:
            raise HTTPBadRequest("The second factor is missing.")
        if login is None and self.request.user is None:
            raise HTTPBadRequest("You should be logged in or 'login' should be available in request params.")
        if new_password != new_password_confirm:
            raise HTTPBadRequest("The new password and the new password confirmation do not match")

        if login is not None:
            user = models.DBSession.query(static.User).filter_by(username=login).one_or_none()
            if user is None:
                _LOG.info("The login '%s' does not exist.", login)
                raise HTTPUnauthorized("See server logs for details")

            if user.deactivated:
                _LOG.info("The login '%s' is deactivated.", login)
                raise HTTPUnauthorized("See server logs for details")

            if self.two_factor_auth and not self._validate_2fa_totp(user, otp):
                _LOG.info("The second factor is wrong for user '%s'.", login)
                raise HTTPUnauthorized("See server logs for details")
        else:
            user = self.request.user

        assert user is not None
        if self.request.registry.validate_user(self.request, user.username, old_password) is None:
            _LOG.info("The old password is wrong for user '%s'.", user.username)
            raise HTTPUnauthorized("See server logs for details")

        user.password = new_password
        user.is_password_changed = True
        models.DBSession.flush()
        _LOG.info("Password changed for user '%s'", user.username)

        headers = remember(self.request, user.username)
        headers.append(("Content-Type", "text/json"))
        return set_common_headers(
            self.request,
            "login",
            Cache.PRIVATE_NO,
            response=Response(json.dumps(self._user(user)), headers=headers),
        )

    @staticmethod
    def generate_password() -> str:
        allchars = "".join(
            [
                string.ascii_letters * 2,
                string.digits * 2,
                string.punctuation,  # One time to have less punctuation char
            ],
        )
        return "".join(secrets.choice(allchars) for i in range(8))

    def _loginresetpassword(
        self,
    ) -> tuple[static.User | None, str | None, str | None, str | None]:
        assert models.DBSession is not None

        username = self.request.POST.get("login")
        if username is None:
            raise HTTPBadRequest("'login' should be available in request params.")
        try:
            user = models.DBSession.query(static.User).filter(static.User.username == username).one()
        except NoResultFound:
            return None, None, None, f"The login '{username}' does not exist."

        if user.email is None or user.email == "":
            return None, None, None, f"The user '{user.username}' has no registered email address."

        password = self.generate_password()
        user.set_temp_password(password)

        return user, username, password, None

    @view_config(route_name="loginresetpassword", renderer="json")  # type: ignore[untyped-decorator]
    def loginresetpassword(self) -> dict[str, Any]:
        if self.authentication_settings.get("openid_connect", {}).get("enabled", False):
            raise HTTPBadRequest("View disabled by OpenID Connect")

        set_common_headers(self.request, "login", Cache.PRIVATE_NO)

        user, username, password, error = self._loginresetpassword()
        if error is not None:
            _LOG.info(error)
            return {"success": True}

        if user is None:
            _LOG.info("The user is not found without any error.")
            return {"success": True}

        if user.deactivated:
            _LOG.info("The user '%s' is deactivated", username)
            return {"success": True}

        send_email_config(
            self.request.registry.settings,
            "reset_password",
            user.email,
            user=username,
            password=password,
            application_url=self.request.route_url("base"),
            current_url=self.request.current_route_url(),
        )

        return {"success": True}

    @view_config(route_name="oauth2introspect")  # type: ignore[untyped-decorator]
    def oauth2introspect(self) -> pyramid.response.Response:
        if self.authentication_settings.get("openid_connect", {}).get("enabled", False):
            raise HTTPBadRequest("View disabled by OpenID Connect")

        _LOG.debug(
            "Call OAuth create_introspect_response with:\nurl: %s\nmethod: %s\nbody:\n%s",
            self.request.current_route_url(_query=self.request.GET),
            self.request.method,
            self.request.body,
        )
        headers, body, status = oauth2.get_oauth_client(
            self.request.registry.settings,
        ).create_introspect_response(
            self.request.current_route_url(_query=self.request.GET),
            self.request.method,
            self.request.body,
            self.request.headers,
        )
        _LOG.debug("OAuth create_introspect_response return status: %s", status)

        # All requests to /token will return a json response, no redirection.
        if status != 200:
            if body:
                raise exception_response(status, detail=body)
            raise exception_response(status)
        return set_common_headers(
            self.request,
            "login",
            Cache.PRIVATE_NO,
            response=Response(body, headers=headers.items()),
        )

    @view_config(route_name="oauth2token")  # type: ignore[untyped-decorator]
    def oauth2token(self) -> pyramid.response.Response:
        if self.authentication_settings.get("openid_connect", {}).get("enabled", False):
            raise HTTPBadRequest("View disabled by OpenID Connect")

        _LOG.debug(
            "Call OAuth create_token_response with:\nurl: %s\nmethod: %s\nbody:\n%s",
            self.request.current_route_url(_query=self.request.GET),
            self.request.method,
            self.request.body,
        )
        headers, body, status = oauth2.get_oauth_client(self.request.registry.settings).create_token_response(
            self.request.current_route_url(_query=self.request.GET),
            self.request.method,
            self.request.body,
            self.request.headers,
            {},
        )
        _LOG.debug("OAuth create_token_response return status: %s", status)

        # All requests to /token will return a json response, no redirection.
        if status != 200:
            if body:
                raise exception_response(status, detail=body)
            raise exception_response(status)
        return set_common_headers(
            self.request,
            "login",
            Cache.PRIVATE_NO,
            response=Response(body, headers=headers.items()),
        )

    @view_config(route_name="oauth2revoke_token")  # type: ignore[untyped-decorator]
    def oauth2revoke_token(self) -> pyramid.response.Response:
        if self.authentication_settings.get("openid_connect", {}).get("enabled", False):
            raise HTTPBadRequest("View disabled by OpenID Connect")

        _LOG.debug(
            "Call OAuth create_revocation_response with:\nurl: %s\nmethod: %s\nbody:\n%s",
            self.request.create_revocation_response(_query=self.request.GET),
            self.request.method,
            self.request.body,
        )
        headers, body, status = oauth2.get_oauth_client(  # pylint: disable=no-member,unrecognized-inline-option
            self.request.registry.settings,
        ).create_authorize_response(
            self.request.current_route_url(_query=self.request.GET),
            self.request.method,
            self.request.body,
            self.request.headers,
        )
        if status != 200:
            if body:
                raise exception_response(status, detail=body)
            raise exception_response(status)
        return set_common_headers(
            self.request,
            "login",
            Cache.PRIVATE_NO,
            response=Response(body, headers=headers.items()),
        )

    @view_config(route_name="oauth2loginform", renderer="login.html")  # type: ignore[untyped-decorator]
    def oauth2loginform(self) -> dict[str, Any]:
        if self.authentication_settings.get("openid_connect", {}).get("enabled", False):
            raise HTTPBadRequest("View disabled by OpenID Connect")

        set_common_headers(self.request, "login", Cache.PUBLIC)

        if self.request.user:
            self._oauth2_login(self.request.user)

        login_param = {"type": "oauth2"}
        login_param.update(self.request.params)
        return {
            "lang": self.lang,
            "login_params": login_param,
            "two_fa": self.two_factor_auth,
        }

    @view_config(route_name="notlogin", renderer="notlogin.html")  # type: ignore[untyped-decorator]
    def notlogin(self) -> dict[str, Any]:
        set_common_headers(self.request, "login", Cache.PUBLIC)

        return {"lang": self.lang}

    @view_config(route_name="oidc_login")  # type: ignore[untyped-decorator]
    def oidc_login(self) -> pyramid.response.Response:
        client = oidc.get_oidc_client(self.request, self.request.host)
        if "came_from" in self.request.params:
            self.request.response.set_cookie(
                "came_from",
                self.request.params["came_from"],
                httponly=True,
                samesite="Lax",
                secure=True,
                domain=self.request.domain,
                max_age=600,
            )

        code_verifier, code_challenge = pkce.generate_pkce_pair()
        self.request.response.set_cookie(
            "code_verifier",
            code_verifier,
            httponly=True,
            samesite="Lax",
            secure=True,
            domain=self.request.domain,
            max_age=600,
        )
        self.request.response.set_cookie(
            "code_challenge",
            code_challenge,
            httponly=True,
            samesite="Lax",
            secure=True,
            domain=self.request.domain,
            max_age=600,
        )

        try:
            url = c2cgeoportal_commons.lib.url.Url(
                client.authorization_code_flow.start_authentication(
                    code_challenge=code_challenge,
                    code_challenge_method="S256",
                ),
            )
            url.add_query(
                self.authentication_settings.get("openid_connect", {}).get("login_extra_params", {}),
            )
            return HTTPFound(location=url.url(), headers=self.request.response.headers)
        finally:
            client.authorization_code_flow.code_challenge = ""

    @view_config(route_name="oidc_callback")  # type: ignore[untyped-decorator]
    def oidc_callback(self) -> pyramid.response.Response:
        client = oidc.get_oidc_client(self.request, self.request.host)
        assert models.DBSession is not None

        if "code_verifier" not in self.request.cookies or "code_challenge" not in self.request.cookies:
            raise HTTPBadRequest("Missing code verifier or code challenge cookies.")

        token_response = client.authorization_code_flow.handle_authentication_result(
            "?" + urllib.parse.urlencode(self.request.params),
            code_verifier=self.request.cookies["code_verifier"],
            code_challenge=self.request.cookies["code_challenge"],
            code_challenge_method="S256",
        )
        self.request.response.delete_cookie("code_verifier")
        self.request.response.delete_cookie("code_challenge")

        remember_object = oidc.OidcRemember(self.request).remember(token_response, self.request.host)

        user: static.User | oidc.DynamicUser | None = self.request.get_user_from_remember(
            remember_object,
            update_create_user=True,
        )
        if user is not None:
            self.request.user_ = user

        if "came_from" in self.request.cookies:
            came_from = self.request.cookies["came_from"]
            self.request.response.delete_cookie("came_from")

            return HTTPFound(location=came_from, headers=self.request.response.headers)

        if user is not None:
            return set_common_headers(
                self.request,
                "login",
                Cache.PRIVATE_NO,
                response=Response(
                    # TODO: respect the user interface... # pylint: disable=fixme
                    json.dumps(
                        {
                            "username": user.username,
                            "email": user.email,
                            "is_intranet": is_intranet(self.request),
                            "functionalities": self._functionality(),
                            "roles": [{"name": r.name, "id": r.id} for r in user.roles],
                        },
                    ),
                    headers=(("Content-Type", "text/json"),),
                ),
            )
        return HTTPUnauthorized("See server logs for details")
