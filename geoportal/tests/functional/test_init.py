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

# pylint: disable=missing-docstring,attribute-defined-outside-init,protected-access,no-value-for-parameter

import base64
import datetime
import json
import time
import types
from unittest.mock import Mock, PropertyMock, patch
from uuid import uuid4

import jwt
import pydantic_core
import pytest
import simple_openid_connect.data
from cryptography.hazmat.primitives.asymmetric import rsa
from pyramid.httpexceptions import HTTPForbidden, HTTPUnauthorized

from c2cgeoportal_geoportal import create_get_user_from_request
from c2cgeoportal_geoportal.lib import oidc
from tests import create_dummy_request


def _encode_jwt_part(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


_JWT_PAYLOAD = _encode_jwt_part(b'{"sub": "user"}')
_ARRAY_HEADER_TOKEN = _encode_jwt_part(b"[1, 2]") + "." + _JWT_PAYLOAD + ".sig"
_NUMERIC_ALG_TOKEN = _encode_jwt_part(b'{"alg": 123, "typ": "JWT"}') + "." + _JWT_PAYLOAD + ".sig"


class TestGetUser:
    @pytest.mark.usefixtures("dbsession", "transact")
    def test_get_user_oidc_enabled_non_json_identity(self, dbsession) -> None:
        from c2cgeoportal_commons.models.static import User

        settings = {
            "authentication": {"openid_connect": {"enabled": True}},
            "authorized_referers": ["example.com"],
        }

        request = create_dummy_request(settings)
        request.referrer = "https://example.com"
        request.host = "example.com"

        request.get_user_from_remember = types.MethodType(oidc.get_user_from_remember, request)

        with patch.object(type(request), "unauthenticated_userid", new_callable=PropertyMock) as mock_userid:
            mock_userid.return_value = "12345"

            test_user = User(username="12345", password="12345")
            dbsession.add(test_user)
            dbsession.flush()

            get_user = create_get_user_from_request(settings)
            user = get_user(request)

            assert user is not None
            assert user.username == "12345"
            assert user.deactivated is False

    @pytest.mark.usefixtures("dbsession", "transact")
    def test_get_user_oidc_bearer_token_query_user_info_false(self, dbsession) -> None:
        from c2cgeoportal_commons.models.static import User

        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

        now = int(time.time())
        token_payload = {
            "iss": "https://sso.example.com",
            "sub": "jwt_test_user",
            "aud": "test_client_id",
            "exp": now + 3600,
            "iat": now,
            "jti": str(uuid4()),
            "client_id": "test_client_id",
            "email": "jwt_test_user@example.com",
            "name": "JWT Test User",
        }
        token = jwt.encode(token_payload, private_key, algorithm="RS256")

        public_numbers = private_key.public_key().public_numbers()
        n = (
            base64.urlsafe_b64encode(
                public_numbers.n.to_bytes(256, byteorder="big"),
            )
            .decode()
            .rstrip("=")
        )
        from cryptojwt.jwk.jwk import key_from_jwk_dict

        jwk_obj = key_from_jwk_dict(
            {
                "use": "sig",
                "kty": "RSA",
                "e": "AQAB",
                "n": n,
            }
        )

        settings = {
            "authentication": {
                "openid_connect": {
                    "enabled": True,
                    "url": "https://sso.example.com",
                    "client_id": "test_client_id",
                },
            },
            "authorized_referers": ["example.com"],
        }

        request = create_dummy_request(settings)
        request.referrer = "https://example.com"
        request.host = "example.com"
        request.headers["Authorization"] = f"Bearer {token}"

        request.get_remember_from_user_info = types.MethodType(oidc.get_remember_from_user_info, request)
        request.get_user_from_remember = types.MethodType(oidc.get_user_from_remember, request)

        test_user = User(username="jwt_test_user", password="jwt_test_user")
        dbsession.add(test_user)
        dbsession.flush()

        with patch("c2cgeoportal_geoportal.lib.oidc.get_oidc_client") as mock_get_client:
            mock_client = Mock()
            mock_client.provider_keys = [jwk_obj]
            mock_client.provider_config = Mock()
            mock_client.provider_config.issuer = "https://sso.example.com"
            mock_client.client_auth = Mock()
            mock_client.client_auth.client_id = "test_client_id"
            mock_get_client.return_value = mock_client

            get_user = create_get_user_from_request(settings)
            user = get_user(request)

            assert user is not None
            assert user.username == "jwt_test_user"
            assert user.deactivated is False

    @pytest.mark.usefixtures("dbsession", "transact")
    def test_get_user_oidc_bearer_token_query_user_info_true(self, dbsession) -> None:
        from c2cgeoportal_commons.models.static import User

        settings = {
            "authentication": {
                "openid_connect": {
                    "enabled": True,
                    "query_user_info": True,
                    "url": "https://sso.example.com",
                    "client_id": "test_client_id",
                },
            },
            "authorized_referers": ["example.com"],
        }

        request = create_dummy_request(settings)
        request.referrer = "https://example.com"
        request.host = "example.com"
        request.headers["Authorization"] = "Bearer dummy_token"

        request.get_remember_from_user_info = types.MethodType(oidc.get_remember_from_user_info, request)
        request.get_user_from_remember = types.MethodType(oidc.get_user_from_remember, request)

        test_user = User(username="fetch_test_user", password="fetch_test_user")
        dbsession.add(test_user)
        dbsession.flush()

        with patch("c2cgeoportal_geoportal.lib.oidc.get_oidc_client") as mock_get_client:
            mock_client = Mock()

            def fetch_userinfo(_token):
                class UserInfo:
                    def dict(self):
                        return {
                            "sub": "fetch_test_user",
                            "email": "fetch_test_user@example.com",
                            "name": "Fetch Test User",
                        }

                return UserInfo()

            mock_client.fetch_userinfo = fetch_userinfo
            mock_get_client.return_value = mock_client

            get_user = create_get_user_from_request(settings)
            user = get_user(request)

            assert user is not None
            assert user.username == "fetch_test_user"
            assert user.deactivated is False

    @pytest.mark.usefixtures("dbsession", "transact")
    def test_get_user_oidc_refresh_when_no_refresh_expires(self, dbsession) -> None:
        from c2cgeoportal_commons.models.static import User

        settings = {
            "authentication": {
                "openid_connect": {
                    "enabled": True,
                    "url": "https://sso.example.com",
                    "client_id": "test_client_id",
                },
            },
            "authorized_referers": ["example.com"],
        }

        request = create_dummy_request(settings, cookies={"refresh_token": "refresh_123"})
        request.referrer = "https://example.com"
        request.host = "example.com"

        request.get_remember_from_user_info = types.MethodType(oidc.get_remember_from_user_info, request)
        request.get_user_from_remember = types.MethodType(oidc.get_user_from_remember, request)

        test_user = User(username="refresh_test_user", password="refresh_test_user")
        dbsession.add(test_user)
        dbsession.flush()

        now = datetime.datetime.now(tz=datetime.UTC)
        remember_object = json.dumps(
            {
                "access_token_expires": (now - datetime.timedelta(hours=1)).isoformat(),
                "refresh_token_expires": None,
                "username": "refresh_test_user",
                "display_name": None,
                "email": None,
                "settings_role": None,
                "roles": [],
            }
        )
        refreshed_object = {
            "access_token_expires": (now + datetime.timedelta(hours=1)).isoformat(),
            "refresh_token_expires": None,
            "username": "refresh_test_user",
            "display_name": "Refresh Test User",
            "email": "refresh_test_user@example.com",
            "settings_role": None,
            "roles": [],
        }

        with (
            patch.object(type(request), "unauthenticated_userid", new_callable=PropertyMock) as mock_userid,
            patch("c2cgeoportal_geoportal.lib.oidc.get_oidc_client") as mock_get_client,
            patch("c2cgeoportal_geoportal.lib.oidc.OidcRemember.remember") as mock_remember,
        ):
            mock_userid.return_value = remember_object
            mock_remember.return_value = refreshed_object

            mock_client = Mock()
            mock_client.exchange_refresh_token = Mock(
                return_value=simple_openid_connect.data.TokenSuccessResponse(
                    access_token="new_access",
                    expires_in=3600,
                    refresh_token="new_refresh",
                    token_type="Bearer",
                    id_token="",
                ),
            )
            mock_get_client.return_value = mock_client

            get_user = create_get_user_from_request(settings)
            user = get_user(request)

            mock_client.exchange_refresh_token.assert_called_once_with("refresh_123")
            assert user is not None
            assert user.username == "refresh_test_user"

    @pytest.mark.usefixtures("dbsession", "transact")
    def test_get_user_oidc_refresh_token_expired(self, dbsession) -> None:
        settings = {
            "authentication": {
                "openid_connect": {
                    "enabled": True,
                    "url": "https://sso.example.com",
                    "client_id": "test_client_id",
                },
            },
            "authorized_referers": ["example.com"],
        }

        request = create_dummy_request(settings, cookies={"refresh_token": "refresh_123"})
        request.referrer = "https://example.com"
        request.host = "example.com"

        request.get_remember_from_user_info = types.MethodType(oidc.get_remember_from_user_info, request)
        request.get_user_from_remember = types.MethodType(oidc.get_user_from_remember, request)

        now = datetime.datetime.now(tz=datetime.UTC)
        remember_object = json.dumps(
            {
                "access_token_expires": (now - datetime.timedelta(hours=1)).isoformat(),
                "refresh_token_expires": None,
                "username": "expired_test_user",
                "display_name": None,
                "email": None,
                "settings_role": None,
                "roles": [],
            }
        )

        with (
            patch.object(type(request), "unauthenticated_userid", new_callable=PropertyMock) as mock_userid,
            patch("c2cgeoportal_geoportal.lib.oidc.get_oidc_client") as mock_get_client,
        ):
            mock_userid.return_value = remember_object

            mock_client = Mock()
            mock_client.exchange_refresh_token = Mock(
                return_value=simple_openid_connect.data.TokenErrorResponse(
                    error="invalid_grant",
                    error_description="The refresh token is expired",
                ),
            )
            mock_get_client.return_value = mock_client

            get_user = create_get_user_from_request(settings)
            user = get_user(request)

            mock_client.exchange_refresh_token.assert_called_once_with("refresh_123")
            assert user is None

    @pytest.mark.usefixtures("dbsession", "transact")
    def test_get_user_oidc_bearer_insufficient_scope(self, dbsession) -> None:
        settings = {
            "authentication": {
                "openid_connect": {
                    "enabled": True,
                    "query_user_info": True,
                    "url": "https://sso.example.com",
                    "client_id": "test_client_id",
                },
            },
            "authorized_referers": ["example.com"],
        }

        request = create_dummy_request(settings)
        request.referrer = "https://example.com"
        request.host = "example.com"
        request.headers["Authorization"] = "Bearer token_without_scope"

        request.get_remember_from_user_info = types.MethodType(oidc.get_remember_from_user_info, request)
        request.get_user_from_remember = types.MethodType(oidc.get_user_from_remember, request)

        with patch("c2cgeoportal_geoportal.lib.oidc.get_oidc_client") as mock_get_client:
            mock_client = Mock()
            mock_client.fetch_userinfo = Mock(
                return_value=simple_openid_connect.data.UserinfoErrorResponse(
                    error="insufficient_scope",
                ),
            )
            mock_get_client.return_value = mock_client

            get_user = create_get_user_from_request(settings)

            # Another error than an invalid token must not fall back to an anonymous or
            # cookie identity, a valid token without the scope is a forbidden request
            with pytest.raises(HTTPForbidden) as exc_info:
                get_user(request)
            assert exc_info.value.status_code == 403
            assert exc_info.value.headers["WWW-Authenticate"] == 'Bearer error="insufficient_scope"'

    @pytest.mark.usefixtures("dbsession", "transact")
    def test_get_user_oidc_bearer_provider_keys_failure(self, dbsession) -> None:
        settings = {
            "authentication": {
                "openid_connect": {
                    "enabled": True,
                    "url": "https://sso.example.com",
                    "client_id": "test_client_id",
                },
            },
            "authorized_referers": ["example.com"],
        }

        request = create_dummy_request(settings)
        request.referrer = "https://example.com"
        request.host = "example.com"
        request.headers["Authorization"] = "Bearer dummy"

        request.get_remember_from_user_info = types.MethodType(oidc.get_remember_from_user_info, request)
        request.get_user_from_remember = types.MethodType(oidc.get_user_from_remember, request)

        with patch("c2cgeoportal_geoportal.lib.oidc.get_oidc_client") as mock_get_client:
            mock_client = Mock()
            # A failure while loading the keys of the provider is a server error, it must not
            # be handled as an invalid token silently switching to another identity
            type(mock_client).provider_keys = PropertyMock(
                side_effect=pydantic_core.ValidationError.from_exception_data("bad JWKS", []),
            )
            mock_get_client.return_value = mock_client

            get_user = create_get_user_from_request(settings)

            with pytest.raises(pydantic_core.ValidationError):
                get_user(request)

    @pytest.mark.usefixtures("dbsession", "transact")
    def test_get_user_oidc_bearer_provider_failure_query_user_info(self, dbsession) -> None:
        settings = {
            "authentication": {
                "openid_connect": {
                    "enabled": True,
                    "query_user_info": True,
                    "url": "https://sso.example.com",
                    "client_id": "test_client_id",
                },
            },
            "authorized_referers": ["example.com"],
        }

        request = create_dummy_request(settings)
        request.referrer = "https://example.com"
        request.host = "example.com"
        request.headers["Authorization"] = "Bearer dummy_token"

        request.get_remember_from_user_info = types.MethodType(oidc.get_remember_from_user_info, request)
        request.get_user_from_remember = types.MethodType(oidc.get_user_from_remember, request)

        with patch("c2cgeoportal_geoportal.lib.oidc.get_oidc_client") as mock_get_client:
            mock_client = Mock()
            # The identity provider answers a non-JSON error page, a valid token must not be
            # silently handled as an invalid token, the failure of the provider is a server error
            mock_client.fetch_userinfo = Mock(
                side_effect=pydantic_core.ValidationError.from_exception_data(
                    "bad response",
                    [],
                )
            )
            mock_get_client.return_value = mock_client

            get_user = create_get_user_from_request(settings)

            with pytest.raises(pydantic_core.ValidationError):
                get_user(request)

    @pytest.mark.usefixtures("dbsession", "transact")
    def test_get_user_oidc_bearer_lowercase_scheme(self, dbsession) -> None:
        from c2cgeoportal_commons.models.static import User

        settings = {
            "authentication": {
                "openid_connect": {
                    "enabled": True,
                    "query_user_info": True,
                    "url": "https://sso.example.com",
                    "client_id": "test_client_id",
                },
            },
            "authorized_referers": ["example.com"],
        }

        request = create_dummy_request(settings)
        request.referrer = "https://example.com"
        request.host = "example.com"
        # The authentication scheme is case-insensitive
        request.headers["Authorization"] = "bearer good_token"

        request.get_remember_from_user_info = types.MethodType(oidc.get_remember_from_user_info, request)
        request.get_user_from_remember = types.MethodType(oidc.get_user_from_remember, request)

        test_user = User(username="scheme_test_user", password="scheme_test_user")
        test_user.email = "scheme_test_user@example.com"
        dbsession.add(test_user)
        dbsession.flush()

        with patch("c2cgeoportal_geoportal.lib.oidc.get_oidc_client") as mock_get_client:
            mock_client = Mock()

            def fetch_userinfo(_token):
                class UserInfo:
                    def dict(self):
                        return {
                            "sub": "scheme_test_user",
                            "email": "scheme_test_user@example.com",
                            "name": "Scheme Test User",
                        }

                return UserInfo()

            mock_client.fetch_userinfo = fetch_userinfo
            mock_get_client.return_value = mock_client

            get_user = create_get_user_from_request(settings)
            user = get_user(request)

            assert user is not None
            assert user.username == "scheme_test_user"

    @pytest.mark.usefixtures("dbsession", "transact")
    def test_get_user_oidc_bearer_invalid_token_query_user_info(self, dbsession) -> None:
        settings = {
            "authentication": {
                "openid_connect": {
                    "enabled": True,
                    "query_user_info": True,
                    "url": "https://sso.example.com",
                    "client_id": "test_client_id",
                },
            },
            "authorized_referers": ["example.com"],
        }

        request = create_dummy_request(settings)
        request.referrer = "https://example.com"
        request.host = "example.com"
        request.headers["Authorization"] = "Bearer invalid_token"

        request.get_remember_from_user_info = types.MethodType(oidc.get_remember_from_user_info, request)
        request.get_user_from_remember = types.MethodType(oidc.get_user_from_remember, request)

        with patch("c2cgeoportal_geoportal.lib.oidc.get_oidc_client") as mock_get_client:
            mock_client = Mock()
            mock_client.fetch_userinfo = Mock(
                return_value=simple_openid_connect.data.UserinfoErrorResponse(error="invalid_token"),
            )
            mock_get_client.return_value = mock_client

            get_user = create_get_user_from_request(settings)
            user = get_user(request)

            assert user is None

    @pytest.mark.usefixtures("dbsession", "transact")
    def test_get_user_oidc_bearer_invalid_jwt(self, dbsession) -> None:
        settings = {
            "authentication": {
                "openid_connect": {
                    "enabled": True,
                    "url": "https://sso.example.com",
                    "client_id": "test_client_id",
                },
            },
            "authorized_referers": ["example.com"],
        }

        request = create_dummy_request(settings)
        request.referrer = "https://example.com"
        request.host = "example.com"
        request.headers["Authorization"] = "Bearer dummy"

        request.get_remember_from_user_info = types.MethodType(oidc.get_remember_from_user_info, request)
        request.get_user_from_remember = types.MethodType(oidc.get_user_from_remember, request)

        with patch("c2cgeoportal_geoportal.lib.oidc.get_oidc_client") as mock_get_client:
            mock_client = Mock()
            mock_client.provider_keys = []
            mock_get_client.return_value = mock_client

            get_user = create_get_user_from_request(settings)
            user = get_user(request)

            assert user is None

    @pytest.mark.usefixtures("dbsession", "transact")
    def test_get_user_oidc_bearer_token_without_user_info(self, dbsession) -> None:
        settings = {
            "authentication": {
                "openid_connect": {
                    "enabled": True,
                    "query_user_info": True,
                    "url": "https://sso.example.com",
                    "client_id": "test_client_id",
                },
            },
            "authorized_referers": ["example.com"],
        }

        request = create_dummy_request(settings)
        request.referrer = "https://example.com"
        request.host = "example.com"
        request.headers["Authorization"] = "Bearer token_without_sub"

        request.get_remember_from_user_info = types.MethodType(oidc.get_remember_from_user_info, request)
        request.get_user_from_remember = types.MethodType(oidc.get_user_from_remember, request)

        with patch("c2cgeoportal_geoportal.lib.oidc.get_oidc_client") as mock_get_client:
            mock_client = Mock()

            def fetch_userinfo(_token):
                class UserInfo:
                    def dict(self):
                        return {"email": "someone@example.com"}

                return UserInfo()

            mock_client.fetch_userinfo = fetch_userinfo
            mock_get_client.return_value = mock_client

            get_user = create_get_user_from_request(settings)

            with pytest.raises(HTTPUnauthorized) as exc_info:
                get_user(request)
            assert exc_info.value.headers["WWW-Authenticate"] == 'Bearer error="invalid_token"'

    @pytest.mark.usefixtures("dbsession", "transact")
    def test_get_user_oidc_bearer_hook_custom_challenge(self, dbsession) -> None:
        settings = {
            "authentication": {
                "openid_connect": {
                    "enabled": True,
                    "query_user_info": True,
                    "url": "https://sso.example.com",
                    "client_id": "test_client_id",
                },
            },
            "authorized_referers": ["example.com"],
        }

        request = create_dummy_request(settings)
        request.referrer = "https://example.com"
        request.host = "example.com"
        request.headers["Authorization"] = "Bearer token"

        def hook(_request, _user_info, _remember_object):
            raise HTTPUnauthorized(
                "Custom reason",
                headers=[("WWW-Authenticate", 'Bearer error="custom_error"'), ("X-Custom", "kept")],
            )

        request.get_remember_from_user_info = types.MethodType(hook, request)
        request.get_user_from_remember = types.MethodType(oidc.get_user_from_remember, request)

        with patch("c2cgeoportal_geoportal.lib.oidc.get_oidc_client") as mock_get_client:
            mock_client = Mock()

            def fetch_userinfo(_token):
                class UserInfo:
                    def dict(self):
                        return {"sub": "someone", "email": "someone@example.com"}

                return UserInfo()

            mock_client.fetch_userinfo = fetch_userinfo
            mock_get_client.return_value = mock_client

            get_user = create_get_user_from_request(settings)

            # The exception raised by the project hook is re-raised as is
            with pytest.raises(HTTPUnauthorized) as exc_info:
                get_user(request)
            assert exc_info.value.message == "Custom reason"
            assert exc_info.value.headers["WWW-Authenticate"] == 'Bearer error="custom_error"'
            assert exc_info.value.headers["X-Custom"] == "kept"

    @pytest.mark.usefixtures("dbsession", "transact")
    def test_get_user_oidc_bearer_malformed_dotted_jwt(self, dbsession) -> None:
        settings = {
            "authentication": {
                "openid_connect": {
                    "enabled": True,
                    "url": "https://sso.example.com",
                    "client_id": "test_client_id",
                },
            },
            "authorized_referers": ["example.com"],
        }

        request = create_dummy_request(settings)
        request.referrer = "https://example.com"
        request.host = "example.com"
        # A token with the JWT shape but with invalid payload parts raises a ValueError subclass
        # (UnicodeDecodeError, binascii.Error, ...) during the decoding
        request.headers["Authorization"] = "Bearer abcd.efgh.ijkl"

        request.get_remember_from_user_info = types.MethodType(oidc.get_remember_from_user_info, request)
        request.get_user_from_remember = types.MethodType(oidc.get_user_from_remember, request)

        with patch("c2cgeoportal_geoportal.lib.oidc.get_oidc_client") as mock_get_client:
            mock_client = Mock()
            mock_client.provider_keys = []
            mock_get_client.return_value = mock_client

            get_user = create_get_user_from_request(settings)
            user = get_user(request)

            assert user is None

    @pytest.mark.usefixtures("dbsession", "transact")
    def test_get_user_oidc_bearer_invalid_fallback_cookie_userinfo_error(self, dbsession) -> None:
        from c2cgeoportal_commons.models.static import User

        settings = {
            "authentication": {
                "openid_connect": {
                    "enabled": True,
                    "query_user_info": True,
                    "url": "https://sso.example.com",
                    "client_id": "test_client_id",
                },
            },
            "authorized_referers": ["example.com"],
        }

        request = create_dummy_request(settings)
        request.referrer = "https://example.com"
        request.host = "example.com"
        request.headers["Authorization"] = "Bearer invalid_token"

        request.get_remember_from_user_info = types.MethodType(oidc.get_remember_from_user_info, request)
        request.get_user_from_remember = types.MethodType(oidc.get_user_from_remember, request)

        test_user = User(username="cookie_test_user", password="cookie_test_user")
        test_user.email = "cookie_test_user@example.com"
        dbsession.add(test_user)
        dbsession.flush()

        now = datetime.datetime.now(tz=datetime.UTC)
        remember_object = json.dumps(
            {
                "access_token_expires": (now + datetime.timedelta(hours=1)).isoformat(),
                "refresh_token_expires": None,
                "username": "cookie_test_user",
                "display_name": None,
                "email": "cookie_test_user@example.com",
                "settings_role": None,
                "roles": [],
            }
        )

        with (
            patch.object(type(request), "unauthenticated_userid", new_callable=PropertyMock) as mock_userid,
            patch("c2cgeoportal_geoportal.lib.oidc.get_oidc_client") as mock_get_client,
        ):
            mock_userid.return_value = remember_object
            mock_client = Mock()
            mock_client.fetch_userinfo = Mock(
                return_value=simple_openid_connect.data.UserinfoErrorResponse(error="invalid_token"),
            )
            mock_get_client.return_value = mock_client

            get_user = create_get_user_from_request(settings)
            user = get_user(request)

            # The invalid Bearer token is ignored and the user of the cookie is used
            assert user is not None
            assert user.username == "cookie_test_user"

    @pytest.mark.usefixtures("dbsession", "transact")
    def test_get_user_oidc_bearer_invalid_fallback_cookie_invalid_jwt(self, dbsession) -> None:
        from c2cgeoportal_commons.models.static import User

        settings = {
            "authentication": {
                "openid_connect": {
                    "enabled": True,
                    "url": "https://sso.example.com",
                    "client_id": "test_client_id",
                },
            },
            "authorized_referers": ["example.com"],
        }

        request = create_dummy_request(settings)
        request.referrer = "https://example.com"
        request.host = "example.com"
        request.headers["Authorization"] = "Bearer dummy"

        request.get_remember_from_user_info = types.MethodType(oidc.get_remember_from_user_info, request)
        request.get_user_from_remember = types.MethodType(oidc.get_user_from_remember, request)

        test_user = User(username="cookie_jwt_test_user", password="cookie_jwt_test_user")
        test_user.email = "cookie_jwt_test_user@example.com"
        dbsession.add(test_user)
        dbsession.flush()

        now = datetime.datetime.now(tz=datetime.UTC)
        remember_object = json.dumps(
            {
                "access_token_expires": (now + datetime.timedelta(hours=1)).isoformat(),
                "refresh_token_expires": None,
                "username": "cookie_jwt_test_user",
                "display_name": None,
                "email": "cookie_jwt_test_user@example.com",
                "settings_role": None,
                "roles": [],
            }
        )

        with (
            patch.object(type(request), "unauthenticated_userid", new_callable=PropertyMock) as mock_userid,
            patch("c2cgeoportal_geoportal.lib.oidc.get_oidc_client") as mock_get_client,
        ):
            mock_userid.return_value = remember_object
            mock_client = Mock()
            mock_client.provider_keys = []
            mock_get_client.return_value = mock_client

            get_user = create_get_user_from_request(settings)
            user = get_user(request)

            # The invalid Bearer token is ignored and the user of the cookie is used
            assert user is not None
            assert user.username == "cookie_jwt_test_user"

    @pytest.mark.usefixtures("dbsession", "transact")
    @pytest.mark.parametrize(
        ("token", "description"),
        [
            (_ARRAY_HEADER_TOKEN, "array header"),
            (_NUMERIC_ALG_TOKEN, "numeric alg"),
        ],
    )
    def test_get_user_oidc_bearer_malformed_jwt_header(self, dbsession, token: str, description: str) -> None:
        del description
        settings = {
            "authentication": {
                "openid_connect": {
                    "enabled": True,
                    "url": "https://sso.example.com",
                    "client_id": "test_client_id",
                },
            },
            "authorized_referers": ["example.com"],
        }

        request = create_dummy_request(settings)
        request.referrer = "https://example.com"
        request.host = "example.com"
        request.headers["Authorization"] = f"Bearer {token}"

        request.get_remember_from_user_info = types.MethodType(oidc.get_remember_from_user_info, request)
        request.get_user_from_remember = types.MethodType(oidc.get_user_from_remember, request)

        with patch("c2cgeoportal_geoportal.lib.oidc.get_oidc_client") as mock_get_client:
            mock_client = Mock()
            mock_client.provider_keys = []
            mock_get_client.return_value = mock_client

            get_user = create_get_user_from_request(settings)
            user = get_user(request)

            # A token with a header that is not an object, or with a non-string algorithm,
            # raises TypeError or AttributeError in the decoder, it's an invalid token and
            # not a server error
            assert user is None

    @pytest.mark.usefixtures("dbsession", "transact")
    def test_get_user_oidc_bearer_token_null_email(self, dbsession) -> None:
        settings = {
            "authentication": {
                "openid_connect": {
                    "enabled": True,
                    "query_user_info": True,
                    "url": "https://sso.example.com",
                    "client_id": "test_client_id",
                },
            },
            "authorized_referers": ["example.com"],
        }

        request = create_dummy_request(settings)
        request.referrer = "https://example.com"
        request.host = "example.com"
        request.headers["Authorization"] = "Bearer token_with_null_email"

        request.get_remember_from_user_info = types.MethodType(oidc.get_remember_from_user_info, request)
        request.get_user_from_remember = types.MethodType(oidc.get_user_from_remember, request)

        with patch("c2cgeoportal_geoportal.lib.oidc.get_oidc_client") as mock_get_client:
            mock_client = Mock()

            def fetch_userinfo(_token):
                class UserInfo:
                    def dict(self):
                        return {"sub": "someone", "email": None, "name": "Someone"}

                return UserInfo()

            mock_client.fetch_userinfo = fetch_userinfo
            mock_get_client.return_value = mock_client

            get_user = create_get_user_from_request(settings)

            # A null email would later fail on an assertion in get_user_from_remember with a 500
            with pytest.raises(HTTPUnauthorized):
                get_user(request)
