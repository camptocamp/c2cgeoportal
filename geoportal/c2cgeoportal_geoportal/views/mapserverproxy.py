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


from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from pyramid.httpexceptions import (
    HTTPForbidden,
    HTTPFound,
    HTTPInternalServerError,
    HTTPUnauthorized,
)
from pyramid.view import view_config

from c2cgeoportal_commons.models import main
from c2cgeoportal_geoportal import OGC_API_ROOT_PATH
from c2cgeoportal_geoportal.lib import get_roles_id, get_roles_name
from c2cgeoportal_geoportal.lib.caching import get_region
from c2cgeoportal_geoportal.lib.common_headers import Cache
from c2cgeoportal_geoportal.lib.filter_capabilities import filter_capabilities
from c2cgeoportal_geoportal.lib.functionality import get_mapserver_substitution_params
from c2cgeoportal_geoportal.views.ogcproxy import OGCProxy

if TYPE_CHECKING:
    from pyramid.request import Request
    from pyramid.response import Response

    from c2cgeoportal_commons.lib.url import Url

_CACHE_REGION = get_region("std")
_LOG = logging.getLogger(__name__)


class MapservProxy(OGCProxy):
    """Proxy for OGC (WMS/WFS) servers."""

    params: dict[str, str] = {}  # noqa: RUF012

    def __init__(self, request: Request) -> None:
        OGCProxy.__init__(self, request)
        self.user = self.request.user

    @view_config(route_name="mapserverproxy")  # type: ignore[untyped-decorator]
    @view_config(route_name="mapserverproxy_post")  # type: ignore[untyped-decorator]
    def proxy(self) -> Response:
        if self.user is None and "authentication_required" in self.request.params:
            _LOG.debug("proxy() detected authentication_required")
            if self.request.registry.settings.get("basicauth", "False").lower() == "true":
                raise HTTPUnauthorized(
                    headers={"WWW-Authenticate": 'Basic realm="Access to restricted layers"'},
                )
            raise HTTPForbidden("Basic auth is not enabled")

        # We have a user logged in. We need to set group_id and possible layer_name in the params. We set
        # layer_name when either QUERY_PARAMS or LAYERS is set in the WMS params, i.e. for GetMap and
        # GetFeatureInfo requests. For GetLegendGraphic requests we do not send layer_name, but MapServer
        # should not use the DATA string for GetLegendGraphic.

        self._setup_auth()

        # Get method
        method = self.request.method

        # we want the browser to cache GetLegendGraphic and
        # DescribeFeatureType requests
        use_cache = False

        errors: set[str] = set()
        if method == "GET":
            # For GET requests, params are added only if the self.request
            # parameter is actually provided.
            if "request" not in self.lower_params:
                self.params = {}
            elif self.ogc_server.type != main.OGCSERVER_TYPE_QGISSERVER or "user_id" not in self.params:
                use_cache = self.lower_params["request"] == "getlegendgraphic"

                # no user_id and role_id or cached queries
                if use_cache and "user_id" in self.params:
                    del self.params["user_id"]
                if use_cache and "role_ids" in self.params:
                    del self.params["role_ids"]

            ogcserver_type = self.lower_params.get("ogcserver_type")
            if ogcserver_type in ("map", "query", "edit"):
                url_methods = {
                    "map": self._get_wms_url,
                    "query": self._get_query_url,
                    "edit": self._get_edit_url,
                }
                _url = url_methods[ogcserver_type](errors)
            elif "service" in self.lower_params and self.lower_params["service"] == "wfs":
                _url = self._get_wfs_url(errors)
            else:
                _url = self._get_wms_url(errors)
        else:
            # POST means WFS
            _url = self._get_wfs_url(errors)

        if _url is None:
            _LOG.error("Error getting the URL:\n%s", "\n".join(errors))
            raise HTTPInternalServerError

        cache_control = (
            Cache.PRIVATE
            if method == "GET"
            and self.lower_params.get("request")
            in (
                "getcapabilities",
                "getlegendgraphic",
                "describefeaturetype",
                "describelayer",
            )
            else Cache.PRIVATE_NO
        )

        headers = self.get_headers()
        # Add headers for Geoserver
        if self._auth == main.OGCSERVER_AUTH_GEOSERVER and self.user is not None:
            headers["sec-username"] = self.user.username
            headers["sec-roles"] = ";".join(get_roles_name(self.request))

        response = self._proxy_callback(
            cache_control,
            "mapserver",
            url=_url,
            params=self.params,
            cache=use_cache,
            headers=headers,
            body=self.request.body,
        )

        if (
            self.lower_params.get("request") == "getmap"
            and not response.content_type.startswith("image/")
            and response.status_code < 400
        ):
            response.status_code = 400

        return response

    @property
    def _auth(self) -> main.OGCServerAuth:
        auth: main.OGCServerAuth = self.ogc_server.auth
        if self.lower_params.get("ogcserver_type") == "query":
            auth = self.ogc_server.query_auth
        elif self.lower_params.get("ogcserver_type") == "edit":
            auth = self.ogc_server.edit_auth
        return auth

    def _setup_auth(self) -> None:
        if self._auth == main.OGCSERVER_AUTH_STANDARD:
            self.params["role_ids"] = ",".join([str(e) for e in get_roles_id(self.request)])

            # In some application we want to display the features owned by a user than we need his id.
            self.params["user_id"] = self.user.id if self.user is not None else "-1"

        # Do not allows direct variable substitution
        for k in list(self.params.keys()):
            if len(k) > 1 and k[:2].capitalize() == "S_":
                _LOG.warning("Direct substitution not allowed (%s=%s).", k, self.params[k])
                del self.params[k]

        if (
            self._auth == main.OGCSERVER_AUTH_STANDARD
            and self.ogc_server.type == main.OGCSERVER_TYPE_MAPSERVER
        ):
            # Add functionalities params
            self.params.update(get_mapserver_substitution_params(self.request))

    @view_config(route_name="mapserverproxy_ogcapi_mapserver")  # type: ignore[untyped-decorator]
    @view_config(route_name="mapserverproxy_ogcapi_mapserver_root")  # type: ignore[untyped-decorator]
    def proxy_ogcapi_mapserver(self) -> Response:
        return self.proxy_ogcapi(OGC_API_ROOT_PATH)

    def proxy_ogcapi(self, subpath: str) -> Response:
        self._setup_auth()

        use_cache = False

        errors: set[str] = set()

        ogcserver_type = self.lower_params.get("ogcserver_type")
        if ogcserver_type in ("map", "query", "edit"):
            url_methods = {
                "map": self._get_wms_url,
                "query": self._get_query_url,
                "edit": self._get_edit_url,
            }
            _url = url_methods[ogcserver_type](errors)
        else:
            # Without an `ogcserver_type` parameter the OGC API is served by the base URL of the
            # OGC server, the WFS URL is a legacy WFS configuration that doesn't serve OGC API.
            _url = self._get_wms_url(errors)
        if _url is not None:
            if self.ogc_server.ogc_api_forward_path:
                # Some backends like QGIS Server build the OGC API links from the request URL path,
                # forward the full path visible by the client (including the entry point) to have
                # correct links in the generated responses.
                _url.path = self.request.path
            else:
                _url.path = "/".join(
                    [_url.path.rstrip("/"), subpath, *self.request.matchdict.get("path", ())],
                )

        if _url is None:
            _LOG.error("Error getting the URL:\n%s", "\n".join(errors))
            raise HTTPInternalServerError

        cache_control = Cache.PRIVATE_NO

        headers = self.get_headers()
        # Add headers for Geoserver
        if self._auth == main.OGCSERVER_AUTH_GEOSERVER and self.user is not None:
            headers["sec-username"] = self.user.username
            headers["sec-roles"] = ";".join(get_roles_name(self.request))

        return self._proxy_callback(
            cache_control,
            "mapserver_ogcapi",
            url=_url,
            params=self.params,
            cache=use_cache,
            headers=headers,
            body=self.request.body,
            # The OGC API backends build the links from the request URL, the original Host header
            # is required to have correct links (protocol and hostname) in the generated responses.
            forward_host=True,
        )

    def _proxy_callback(
        self,
        cache_control: Cache,
        service_name: str,
        url: Url,
        params: dict[str, str],
        **kwargs: Any,
    ) -> Response:
        if self.request.matched_route.name.endswith("_path"):
            if self.request.matchdict["path"] == ("favicon.ico",):
                return HTTPFound("/favicon.ico")
            url = url.clone()
            url.path = self.request.path

        response = self._proxy(url=url, params=params, **kwargs)

        content = response.content
        if self.lower_params.get("request") == "getcapabilities":
            content = filter_capabilities(
                self.request,
                response.text,
                self.lower_params.get("service") == "wms",
                url,
                self.request.headers,
            ).encode("utf-8")

        content_type = response.headers["Content-Type"]

        return self._build_response(
            response,
            content,
            cache_control,
            service_name,
            content_type=content_type,
        )
