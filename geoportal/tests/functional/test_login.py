# Copyright (c) 2013-2026, Camptocamp SA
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

# pylint: disable=missing-docstring,attribute-defined-outside-init,protected-access


import json
import logging
from unittest import TestCase

import pytest
import transaction
from geoalchemy2 import WKTElement
from pyramid import testing

from tests.functional import (
    cleanup_db,
    create_dummy_request,
    fill_tech_user_functionality,
    mapserv_url,
    setup_db,
)

_LOG = logging.getLogger(__name__)


class TestLoginView(TestCase):
    def setup_method(self, _) -> None:
        # Always see the diff
        # https://docs.python.org/2/library/unittest.html#unittest.TestCase.maxDiff
        self.maxDiff = None  # pylint: disable=invalid-name
        self._tables = []

        from c2cgeoportal_commons.models import DBSession
        from c2cgeoportal_commons.models.main import Role
        from c2cgeoportal_commons.models.static import User

        setup_db()

        role1 = Role(name="__test_role1")
        user1 = User(username="__test_user1", password="__test_user1", settings_role=role1, roles=[role1])
        user1.email = "__test_user1@example.com"

        role2 = Role(name="__test_role2", extent=WKTElement("POLYGON((1 2, 1 4, 3 4, 3 2, 1 2))", srid=21781))
        user2 = User(username="__test_user2", password="__test_user2", settings_role=role2, roles=[role2])

        user3 = User(username="__test_user3", password="__test_user3", settings_role=role1, roles=[role1])
        user3.is_password_changed = True
        user3.deactivated = True

        DBSession.add_all([user1, user2, user3])
        DBSession.flush()

        self.role1_id = role1.id

        transaction.commit()

    def teardown_method(self, _) -> None:
        testing.tearDown()

        cleanup_db()

    @staticmethod
    def _create_request_obj(username=None, params=None, **kwargs):
        if params is None:
            params = {}
        from c2cgeoportal_commons.models import DBSession
        from c2cgeoportal_commons.models.static import User

        request = create_dummy_request(authentication=True, **kwargs)
        request.route_url = lambda url, **kwargs: mapserv_url
        request.interface_name = "desktop"
        request.params = params

        if username is not None:
            request.user = DBSession.query(User).filter_by(username=username).one()

        return request

    #
    # login/logout tests
    #

    def test_login_success(self) -> None:
        from pyramid.httpexceptions import HTTPUnauthorized

        from c2cgeoportal_commons.models import DBSession
        from c2cgeoportal_commons.models.static import User
        from c2cgeoportal_geoportal.views.login import Login

        user = DBSession.query(User).filter_by(username="__test_user1").one()
        user.is_password_changed = True

        request = self._create_request_obj(
            params={"came_from": "/came_from"},
            POST={"login": "__test_user1", "password": "__test_user1"},
        )
        response = Login(request).login()
        assert response.status_int == 302, response.body
        assert response.headers["Location"] == "/came_from"

        request = self._create_request_obj(POST={"login": "__test_user1", "password": "__test_user1"})
        response = Login(request).login()
        assert response.status_int == 200, response.body
        assert json.loads(response.body.decode("utf-8")) == {
            "username": "__test_user1",
            "display_name": "__test_user1",
            "email": "__test_user1@example.com",
            "is_intranet": False,
            "login_type": "local",
            "two_factor_enable": False,
            "roles": [{"name": "__test_role1", "id": self.role1_id}],
            "functionalities": {},
        }

        request = self._create_request_obj(POST={"login": "__test_user1", "password": "bad password"})
        login = Login(request)
        self.assertRaises(HTTPUnauthorized, login.login)

    def test_logout_no_auth(self) -> None:
        from pyramid.httpexceptions import HTTPUnauthorized

        from c2cgeoportal_geoportal.views.login import Login

        request = self._create_request_obj(path="/", params={"came_from": "/came_from"})
        login = Login(request)
        with pytest.raises(HTTPUnauthorized):
            login.logout()

    def test_logout(self) -> None:
        from c2cgeoportal_commons.models import DBSession
        from c2cgeoportal_commons.models.static import User
        from c2cgeoportal_geoportal.views.login import Login

        request = self._create_request_obj(path="/")
        request.user = DBSession.query(User).filter_by(username="__test_user1").one()
        response = Login(request).logout()
        assert response.status_int == 200, response.body
        assert response.body.decode("utf-8") == "true"

        request = self._create_request_obj(path="/")
        request.route_url = lambda url: "/dummy/route/url"
        request.user = DBSession.query(User).filter_by(username="__test_user1").one()
        response = Login(request).logout()
        assert response.status_int == 200, response.body
        assert response.body.decode("utf-8") == "true"

    def test_reset_password(self) -> None:
        from c2cgeoportal_commons.models import DBSession
        from c2cgeoportal_commons.models.static import User
        from c2cgeoportal_geoportal.views.login import Login

        request = self._create_request_obj(POST={"login": "__test_user1"})
        user, username, password, _ = Login(request)._loginresetpassword()

        assert user.temp_password is not None
        assert username == "__test_user1"

        request = self._create_request_obj(POST={"login": username, "password": password})
        response = Login(request).login()
        assert response.status_int == 200, response.body
        assert json.loads(response.body.decode("utf-8")) == {
            "username": "__test_user1",
            "is_password_changed": False,
            "two_factor_enable": False,
        }

        request = self._create_request_obj(
            POST={
                "login": username,
                "oldPassword": password,
                "newPassword": "1234",
                "confirmNewPassword": "1234",
            },
        )
        response = Login(request).change_password()

        assert json.loads(response.body.decode("utf-8")) == {
            "username": "__test_user1",
            "display_name": "__test_user1",
            "email": "__test_user1@example.com",
            "is_intranet": False,
            "login_type": "local",
            "two_factor_enable": False,
            "roles": [{"name": "__test_role1", "id": self.role1_id}],
            "functionalities": {},
        }

        user = DBSession.query(User).filter(User.username == "__test_user1").first()
        assert user.temp_password is None
        assert user.password is not None
        assert len(user.password) != 0

    def test_change_password_no_params(self) -> None:
        from pyramid.httpexceptions import HTTPBadRequest

        from c2cgeoportal_geoportal.views.login import Login

        request = self._create_request_obj(username="__test_user1", params={"lang": "en"}, POST={})
        login = Login(request)
        self.assertRaises(HTTPBadRequest, login.change_password)

    def test_change_password_wrong_old(self) -> None:
        from pyramid.httpexceptions import HTTPUnauthorized

        from c2cgeoportal_geoportal.views.login import Login

        request = self._create_request_obj(
            username="__test_user1",
            params={"lang": "en"},
            POST={"oldPassword": "wrong", "newPassword": "1234", "confirmNewPassword": "1234"},
        )
        login = Login(request)
        with pytest.raises(HTTPUnauthorized):
            login.change_password()

    def test_change_password_different(self) -> None:
        from pyramid.httpexceptions import HTTPBadRequest

        from c2cgeoportal_geoportal.views.login import Login

        request = self._create_request_obj(
            username="__test_user1",
            params={"lang": "en"},
            POST={"oldPassword": "__test_user1", "newPassword": "1234", "confirmNewPassword": "12345"},
        )
        login = Login(request)
        with pytest.raises(HTTPBadRequest):
            login.change_password()

    def test_change_password_good_is_password_changed(self) -> None:
        import sys

        if sys.version_info >= (3, 13):
            import crypt_r as crypt
        else:
            import crypt

        from c2cgeoportal_geoportal.views.login import Login

        request = self._create_request_obj(
            params={"lang": "en"},
            POST={
                "login": "__test_user1",
                "oldPassword": "__test_user1",
                "newPassword": "1234",
                "confirmNewPassword": "1234",
            },
        )

        from c2cgeoportal_commons.models import DBSession
        from c2cgeoportal_commons.models.static import User

        user = DBSession.query(User).filter_by(username="__test_user1").one()
        assert user.is_password_changed is False
        assert user._password == crypt.crypt("__test_user1", user._password)
        login = Login(request)
        assert login.change_password() is not None
        user = DBSession.query(User).filter_by(username="__test_user1").one()
        assert user.is_password_changed is True
        assert user._password == crypt.crypt("1234", user._password)

    def test_login_0(self) -> None:
        from c2cgeoportal_commons.models import DBSession
        from c2cgeoportal_geoportal.views.login import Login

        request = self._create_request_obj()
        request.get_organization_role = lambda role_type: role_type
        request.is_valid_referer = True
        request.user = None
        login = Login(request)

        request.path = "/for_test"
        response = login.loginform403()
        assert response["login_params"] == {"came_from": "/for_test"}

        request.path = "/for_test"
        request.GET = {"test": "123"}
        response = login.loginform403()
        assert response["login_params"] == {"came_from": "/for_test?test=123"}

        request.params = {"came_from": "/for_a_second_test"}
        login = Login(request)
        response = login.loginform()
        assert response["login_params"] == {"came_from": "/for_a_second_test"}

        login = Login(request)
        request.params = {}
        response = login.loginform()
        assert response["login_params"] == {"came_from": "/"}

        request.registry.settings = {
            "functionalities": {"available_in_templates": ["func"]},
            "admin_interface": {"available_functionalities": [{"name": "func"}]},
        }
        fill_tech_user_functionality("anonymous", (("func", "anon"), ("toto", "anon_value2")), DBSession)
        fill_tech_user_functionality("registered", (("func", "reg"),), DBSession)
        login = Login(request)
        assert login.loginuser()["functionalities"] == {"func": ["anon"]}

        class R:
            id = 123

            def __init__(self, name, functionalities) -> None:
                self.name = name
                self.functionalities = functionalities

        class U:
            username = "__test_user"
            display_name = "Test User"
            is_password_changed = True
            email = "info@example.com"
            settings_role = None

            def __init__(self, role="__test_role", functionalities=None) -> None:
                if functionalities is None:
                    functionalities = []
                self.roles = [R(role, functionalities)]

        request.user = U()
        login = Login(request)
        expected = {
            "username": "__test_user",
            "display_name": "Test User",
            "email": "info@example.com",
            "is_intranet": False,
            "login_type": "local",
            "two_factor_enable": False,
            "roles": [{"name": "__test_role", "id": 123}],
            "functionalities": {"func": ["reg"]},
        }
        assert login.loginuser() == expected

        class F:
            name = "func"
            value = "value"

        request.user = U("__test_role2", [F()])
        del request.response.headers["Vary"]
        login = Login(request)
        expected = {
            "username": "__test_user",
            "display_name": "Test User",
            "email": "info@example.com",
            "is_intranet": False,
            "login_type": "local",
            "two_factor_enable": False,
            "roles": [{"name": "__test_role2", "id": 123}],
            "functionalities": {"func": ["value"]},
        }
        assert login.loginuser() == expected
        assert (
            request.response.headers["Vary"]
            == "Origin, Access-Control-Request-Headers, Cookie, Authorization"
        )

    def test_loginform403_oidc(self) -> None:
        import urllib.parse

        from c2cgeoportal_geoportal.views.login import Login

        request = self._create_request_obj(
            additional_settings={
                "authentication": {"openid_connect": {"enabled": True}},
            }
        )
        request.get_organization_role = lambda role_type: role_type
        request.is_valid_referer = True
        request.user = None
        request.path = "/for_test"
        request.headers["Accept"] = "text/html,application/xhtml+xml"
        request.route_url = lambda name, **kwargs: (
            f"/{name}?{urllib.parse.urlencode(kwargs.get('_query', {}))}"
        )

        response = Login(request).loginform403()

        assert response.status_int == 302
        assert response.headers["Location"] == "/oidc_login?came_from=%2Ffor_test"

        # A form navigation POST has an Origin header but must still be redirected to the login
        request.headers["Origin"] = "https://example.com"
        request.headers["Sec-Fetch-Mode"] = "navigate"
        request.headers["Accept"] = "text/html,application/xhtml+xml"
        response = Login(request).loginform403()
        assert response.status_int == 302
        assert "Sec-Fetch-Mode" in response.headers["Vary"]

        # A form navigation POST without the Fetch Metadata request headers, that still sends
        # an Origin header, a form content type and accepts text/html, must be redirected
        del request.headers["Sec-Fetch-Mode"]
        request.method = "POST"
        request.headers["Content-Type"] = "application/x-www-form-urlencoded"
        response = Login(request).loginform403()
        assert response.status_int == 302

        # A form with enctype=text/plain is also a form navigation
        request.headers["Content-Type"] = "text/plain"
        response = Login(request).loginform403()
        assert response.status_int == 302

        # A cross-origin JSON POST accepting text/html is a fetch request and not a form
        request.headers["Content-Type"] = "application/json"
        response = Login(request).loginform403()
        assert response.status_int == 401

        # text/plain+json is not the text/plain form encoding
        request.headers["Content-Type"] = "text/plain+json"
        response = Login(request).loginform403()
        assert response.status_int == 401

        # A fetch request with a string body sends text/plain with a charset parameter
        request.headers["Content-Type"] = "text/plain;charset=UTF-8"
        response = Login(request).loginform403()
        assert response.status_int == 401

        # The HTML form encoding is the bare text/plain media type
        request.headers["Content-Type"] = "text/plain"
        response = Login(request).loginform403()
        assert response.status_int == 302

        # A fetch request with a URLSearchParams body sends URL-encoded with a charset
        request.headers["Content-Type"] = "application/x-www-form-urlencoded;charset=UTF-8"
        response = Login(request).loginform403()
        assert response.status_int == 401

        # A multipart form navigation keeps its boundary parameter
        request.headers["Content-Type"] = "multipart/form-data; boundary=----WebKitFormBoundary"
        response = Login(request).loginform403()
        assert response.status_int == 302

        # A cross-origin GET without the Fetch Metadata request headers is a fetch request
        request.method = "GET"
        response = Login(request).loginform403()
        assert response.status_int == 401

        # A request that explicitly rejects text/html with the quality value q=0 is a fetch
        # request and not a navigation, even without an Origin header
        del request.headers["Origin"]
        request.headers["Accept"] = "application/json, text/html;q=0"
        response = Login(request).loginform403()
        assert response.status_int == 401

        # A request that accepts text/html with a non-zero quality value is still a navigation
        request.headers["Accept"] = "application/json, text/html;q=0.5"
        response = Login(request).loginform403()
        assert response.status_int == 302

    def test_loginform403_oidc_cors(self) -> None:
        from c2cgeoportal_geoportal.views.login import Login

        request = self._create_request_obj(
            additional_settings={
                "authentication": {"openid_connect": {"enabled": True}},
                "headers": {"error": {"access_control_allow_origin": ["https://example.com"]}},
            }
        )
        request.get_organization_role = lambda role_type: role_type
        request.is_valid_referer = True
        request.user = None
        request.path = "/for_test"
        request.headers["Origin"] = "https://example.com"
        request.headers["Sec-Fetch-Mode"] = "cors"

        response = Login(request).loginform403()

        assert response.status_int == 401
        assert response.headers["Access-Control-Allow-Origin"] == "https://example.com"
        assert response.headers["Access-Control-Allow-Credentials"] == "true"
        assert response.headers["WWW-Authenticate"] == "Bearer"
        assert "Sec-Fetch-Mode" in response.headers["Vary"]
        assert "Referer" in response.headers["Vary"]

        # An XMLHttpRequest without the Fetch Metadata request headers is also a 401
        del request.headers["Sec-Fetch-Mode"]
        request.headers["X-Requested-With"] = "XMLHttpRequest"
        response = Login(request).loginform403()
        assert response.status_int == 401

        # A fetch request without the Fetch Metadata and without X-Requested-With is also a 401
        del request.headers["X-Requested-With"]
        request.headers["Accept"] = "application/json"
        response = Login(request).loginform403()
        assert response.status_int == 401

    def test_loginform403_oidc_bearer_client(self) -> None:
        from c2cgeoportal_geoportal.views.login import Login

        request = self._create_request_obj(
            additional_settings={
                "authentication": {"openid_connect": {"enabled": True}},
                "headers": {"error": {"access_control_allow_origin": ["https://example.com"]}},
            }
        )
        request.get_organization_role = lambda role_type: role_type
        request.is_valid_referer = True
        request.user = None
        request.path = "/for_test"
        # A native client like QGIS, without Origin nor Fetch Metadata headers
        request.headers["Authorization"] = "Bearer rejected_token"
        request.headers["Accept"] = "*/*"

        response = Login(request).loginform403()

        assert response.status_int == 401
        # The invalid_token challenge is only added when the token was effectively rejected by
        # the user resolution, the forbidden view cannot distinguish it from an invalid referrer
        assert response.headers["WWW-Authenticate"] == "Bearer"

        # The authentication scheme is case-insensitive
        request.headers["Authorization"] = "bearer lowercase_scheme"
        response = Login(request).loginform403()
        assert response.status_int == 401

    def test_loginform403_legacy_webview(self) -> None:
        from c2cgeoportal_geoportal.views.login import Login

        request = self._create_request_obj(
            additional_settings={
                "authentication": {"openid_connect": {"enabled": True}},
                "headers": {"error": {"access_control_allow_origin": ["https://example.com"]}},
            }
        )
        request.get_organization_role = lambda role_type: role_type
        request.is_valid_referer = True
        request.user = None
        request.path = "/for_test"
        # Android WebViews add their package name to the X-Requested-With header of the
        # ordinary navigations, they must be redirected to the login and not answer a 401
        request.headers["X-Requested-With"] = "org.example.app"
        request.headers["Accept"] = "text/html,application/xhtml+xml"

        response = Login(request).loginform403()

        assert response.status_int == 302

    def test_loginform403_cross_origin_html_fetch(self) -> None:
        from c2cgeoportal_geoportal.views.login import Login

        request = self._create_request_obj(
            additional_settings={
                "authentication": {"openid_connect": {"enabled": True}},
                "headers": {"error": {"access_control_allow_origin": ["https://example.com"]}},
            }
        )
        request.get_organization_role = lambda role_type: role_type
        request.is_valid_referer = True
        request.user = None
        request.path = "/for_test"
        # A fetch request with an Origin header is never a link navigation, even when it
        # accepts text/html and doesn't send the Fetch Metadata request headers
        request.headers["Origin"] = "https://example.com"
        request.headers["Accept"] = "text/html"

        response = Login(request).loginform403()

        assert response.status_int == 401

    def test_loginform403_authenticated_lookup_unauthorized(self) -> None:
        from unittest.mock import PropertyMock, patch

        from pyramid.httpexceptions import HTTPUnauthorized

        from c2cgeoportal_geoportal.views.login import Login

        request = self._create_request_obj(
            additional_settings={
                "authentication": {"openid_connect": {"enabled": True}},
                "headers": {"error": {"access_control_allow_origin": ["https://example.com"]}},
            }
        )
        request.get_organization_role = lambda role_type: role_type
        request.is_valid_referer = True
        request.path = "/for_test"
        request.headers["Origin"] = "https://example.com"

        # The lookup of the authenticated user id resolves the user through the groups finder,
        # a rejected Bearer token raises here, the exception view must answer it with the
        # CORS headers and not let it escape
        rejected = HTTPUnauthorized(
            "See server logs for details",
            headers=[("WWW-Authenticate", 'Bearer error="invalid_token"')],
        )
        with patch.object(
            type(request), "authenticated_userid", new_callable=PropertyMock, side_effect=rejected
        ):
            response = Login(request).loginform403()

        assert response.status_int == 401
        assert response.headers["Access-Control-Allow-Origin"] == "https://example.com"
        assert response.headers["WWW-Authenticate"] == 'Bearer error="invalid_token"'
        assert "Referer" in response.headers["Vary"]

    def test_loginform403_user_unauthorized(self) -> None:
        from unittest.mock import PropertyMock, patch

        from pyramid.httpexceptions import HTTPUnauthorized

        from c2cgeoportal_geoportal.views.login import Login

        request = self._create_request_obj(
            additional_settings={
                "authentication": {"openid_connect": {"enabled": True}},
                "headers": {"error": {"access_control_allow_origin": ["https://example.com"]}},
            }
        )
        request.get_organization_role = lambda role_type: role_type
        request.is_valid_referer = True
        request.path = "/for_test"
        request.headers["Origin"] = "https://example.com"
        request.headers["Authorization"] = "Bearer rejected_token"

        rejected = HTTPUnauthorized(
            "See server logs for details",
            headers=[("WWW-Authenticate", 'Bearer error="invalid_token"')],
        )
        with patch.object(
            type(request), "user", new_callable=PropertyMock, side_effect=rejected
        ) as mock_user:
            response = Login(request).loginform403()
            mock_user.assert_called_once()

        # The invalid Bearer token 401 is returned with its challenge and the error headers
        # instead of escaping this exception view
        assert response.status_int == 401
        assert response.headers["WWW-Authenticate"] == 'Bearer error="invalid_token"'
        assert response.headers["Access-Control-Allow-Origin"] == "https://example.com"
        assert "Sec-Fetch-Mode" in response.headers["Vary"]

    def test_loginform403_basic_auth(self) -> None:
        from c2cgeoportal_commons.models import DBSession
        from c2cgeoportal_commons.models.static import User
        from c2cgeoportal_geoportal.views.login import Login

        request = self._create_request_obj()
        request.get_organization_role = lambda role_type: role_type
        request.is_valid_referer = True
        request.path = "/for_test"
        # The unauthenticated user id of the Basic authentication is set even with a rejected
        # password, the user must not be resolved in this case, the login form must be shown
        request.user = DBSession.query(User).filter_by(username="__test_user1").one()
        request.headers["Origin"] = "https://example.com"

        response = Login(request).loginform403()

        # No OpenID Connect, the default login form is returned
        assert isinstance(response, dict)
        assert response["login_params"] == {"came_from": "/for_test"}

    def test_loginform403_bearer_user(self) -> None:
        from c2cgeoportal_commons.models import DBSession
        from c2cgeoportal_commons.models.static import User
        from c2cgeoportal_geoportal.views.login import Login

        request = self._create_request_obj(
            additional_settings={
                "authentication": {"openid_connect": {"enabled": True}},
                "headers": {"error": {"access_control_allow_origin": ["https://example.com"]}},
            }
        )
        request.get_organization_role = lambda role_type: role_type
        request.is_valid_referer = True
        request.path = "/for_test"
        request.user = DBSession.query(User).filter_by(username="__test_user1").one()
        request.headers["Origin"] = "https://example.com"
        request.headers["Sec-Fetch-Mode"] = "cors"
        request.headers["Authorization"] = "Bearer some_token"

        response = Login(request).loginform403()

        # A user identified by its Bearer token without the permission gets a 403,
        # a 401 would incorrectly ask the client to authenticate again
        assert response.status_int == 403
        assert response.headers["Access-Control-Allow-Origin"] == "https://example.com"

    def test_loginform403_basic_rejected(self) -> None:
        from c2cgeoportal_commons.models import DBSession
        from c2cgeoportal_commons.models.static import User
        from c2cgeoportal_geoportal.views.login import Login

        request = self._create_request_obj(
            additional_settings={
                "authentication": {"openid_connect": {"enabled": True}},
                "basicauth": "True",
                "headers": {"error": {"access_control_allow_origin": ["https://example.com"]}},
            }
        )
        request.get_organization_role = lambda role_type: role_type
        request.is_valid_referer = True
        request.path = "/for_test"
        # The unauthenticated user id of the Basic authentication is set even with a rejected
        # password, the request must not be classified as an identified user
        request.user = DBSession.query(User).filter_by(username="__test_user1").one()
        request.headers["Origin"] = "https://example.com"
        request.headers["Authorization"] = "Basic dGVzdA=="
        request.headers["Accept"] = "*/*"

        response = Login(request).loginform403()

        # An authentication failure answer a 401, not a 403 nor the login form, with a Basic
        # challenge as the client used the Basic scheme
        assert response.status_int == 401
        assert response.headers["WWW-Authenticate"] == 'Basic realm="Access to the application"'

        # Without the Basic scheme enabled, no credentials prompt is triggered
        request.registry.settings["basicauth"] = "False"
        response = Login(request).loginform403()
        assert response.status_int == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"

    def test_loginform403_insufficient_scope_dispatch(self) -> None:
        from pyramid.httpexceptions import HTTPForbidden

        from c2cgeoportal_geoportal.views.login import Login

        request = self._create_request_obj(
            additional_settings={
                "authentication": {"openid_connect": {"enabled": True}},
                "headers": {"error": {"access_control_allow_origin": ["https://example.com"]}},
            }
        )
        request.get_organization_role = lambda role_type: role_type
        request.is_valid_referer = True
        request.path = "/for_test"
        request.headers["Origin"] = "https://example.com"
        request.headers["Authorization"] = "Bearer token_without_scope"
        # The user resolution already cached no user and raised this forbidden exception
        request.user = None
        request.exception = HTTPForbidden(
            "See server logs for details",
            headers=[("WWW-Authenticate", 'Bearer error="insufficient_scope"')],
        )

        response = Login(request).loginform403()

        # The 403 status and its challenge are preserved
        assert response.status_int == 403
        assert response.headers["WWW-Authenticate"] == 'Bearer error="insufficient_scope"'
        assert response.headers["Access-Control-Allow-Origin"] == "https://example.com"

    def test_loginform403_authenticated(self) -> None:
        from unittest.mock import PropertyMock, patch

        from c2cgeoportal_geoportal.views.login import Login

        request = self._create_request_obj(
            additional_settings={
                "authentication": {"openid_connect": {"enabled": True}},
                "headers": {"error": {"access_control_allow_origin": ["https://example.com"]}},
            }
        )
        request.get_organization_role = lambda role_type: role_type
        request.is_valid_referer = True
        request.path = "/for_test"
        request.headers["Origin"] = "https://example.com"

        with patch.object(type(request), "authenticated_userid", new_callable=PropertyMock) as mock_userid:
            mock_userid.return_value = "__test_user1"
            response = Login(request).loginform403()

        assert response.status_int == 403
        assert response.headers["Access-Control-Allow-Origin"] == "https://example.com"
        assert response.headers["Access-Control-Allow-Credentials"] == "true"

    def test_intranet(self) -> None:
        from c2cgeoportal_geoportal.views.login import Login
        from tests import DummyRequest

        request = DummyRequest()
        request.registry.settings = {"intranet": {"networks": ["192.168.1.0/255.255.255.0"]}}
        request.user = None

        login = Login(request)
        assert login.loginuser() == {
            "is_intranet": False,
            "login_type": "local",
            "functionalities": {},
            "two_factor_enable": False,
        }

        request.client_addr = "192.168.1.20"
        login = Login(request)
        assert login.loginuser() == {
            "is_intranet": True,
            "login_type": "local",
            "functionalities": {},
            "two_factor_enable": False,
        }

        class G:
            id = 123

            def __init__(self, name, functionalities) -> None:
                self.name = name
                self.functionalities = functionalities

        class U:
            username = "__test_user"
            display_name = "Test User"
            is_password_changed = True
            email = "info@example.com"

            def __init__(self, role="__test_role", functionalities=None) -> None:
                if functionalities is None:
                    functionalities = []
                self.roles = [G(role, functionalities)]

        request.user = U()

        login = Login(request)
        request.client_addr = "192.168.2.20"
        assert login.loginuser() == {
            "username": "__test_user",
            "display_name": "Test User",
            "email": "info@example.com",
            "functionalities": {},
            "is_intranet": False,
            "login_type": "local",
            "roles": [{"id": 123, "name": "__test_role"}],
            "two_factor_enable": False,
        }

        login = Login(request)
        request.client_addr = "192.168.1.20"
        assert login.loginuser() == {
            "username": "__test_user",
            "display_name": "Test User",
            "email": "info@example.com",
            "functionalities": {},
            "is_intranet": True,
            "login_type": "local",
            "roles": [{"id": 123, "name": "__test_role"}],
            "two_factor_enable": False,
        }

    def test_deactivated_user(self) -> None:
        from c2cgeoportal_geoportal.views.login import Login

        request = self._create_request_obj(user="__test_user3")
        login = Login(request)
        assert request.authenticated_userid == "__test_user3"
        assert login.loginuser().get("username") is None
