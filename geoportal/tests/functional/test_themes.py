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

import pytest

from tests.functional import create_dummy_request, mapserv_url
from tests.functional import setup_common as setup_module  # noqa
from tests.functional import teardown_common as teardown_module  # noqa


@pytest.fixture
def themes_setup(dbsession, transact, default_ogcserver):
    from c2cgeoportal_commons.models.main import (
        OGCSERVER_AUTH_NOAUTH,
        OGCSERVER_AUTH_STANDARD,
        Dimension,
        Functionality,
        Interface,
        LayerGroup,
        LayerWMS,
        LayerWMTS,
        Metadata,
        OGCServer,
        Theme,
        TreeItem,
    )

    main = Interface(name="desktop")
    mobile = Interface(name="mobile")
    min_levels = Interface(name="min_levels")

    ogc_server_internal = dbsession.query(OGCServer).filter(OGCServer.name == "__test_ogc_server").one()
    ogc_server_internal.query_url = "http://other/ci/mapserv"
    ogc_server_internal.edit_url = "http://other/ci/mapserv"

    ogc_server_external = OGCServer(
        name="__test_ogc_server_chtopo",
        url="https://wms.geo.admin.ch/",
        image_type="image/jpeg",
        auth=OGCSERVER_AUTH_NOAUTH,
    )
    ogc_server_external.wfs_support = False
    ogc_server_external.query_url = "https://wms.geo.admin.ch/query"
    ogc_server_external.query_protocol = "WMS/GetFeatureInfo"
    ogc_server_external.query_auth = OGCSERVER_AUTH_NOAUTH
    ogc_server_external.edit_url = "https://wms.geo.admin.ch/edit"
    ogc_server_external.edit_auth = OGCSERVER_AUTH_NOAUTH
    # The edit protocol is disabled, the `uses.edit` should not be published.
    ogc_server_external.edit_protocol = None

    # An OGC server with "No auth" defined with the internal `config://` schema, the internal
    # schema should be interpreted and never exposed to the client.
    ogc_server_config_url = OGCServer(
        name="__test_ogc_server_config_url",
        url="config://mapserver/mapserv_proxy/Map?map=Map",
        auth=OGCSERVER_AUTH_NOAUTH,
    )
    ogc_server_config_url.wfs_support = False
    ogc_server_config_url.query_url = "config://mapserver/mapserv_proxy/Map?map=Query"
    ogc_server_config_url.query_auth = OGCSERVER_AUTH_NOAUTH
    ogc_server_config_url.edit_url = "config://mapserver/mapserv_proxy/Map?map=Edit"
    ogc_server_config_url.edit_auth = OGCSERVER_AUTH_NOAUTH

    # An OGC server proxied by the map proxy with the OGC API protocols and without URL defined for
    # the uses, the published URLs should be the OGC API paths of the proxy.
    ogc_server_ogc_api = OGCServer(
        name="__test_ogc_server_ogc_api",
        url=mapserv_url,
        type="mapserver",
        image_type="image/png",
    )
    ogc_server_ogc_api.wfs_support = False
    ogc_server_ogc_api.auth = OGCSERVER_AUTH_STANDARD
    ogc_server_ogc_api.map_protocol = "OGC API - Maps"
    ogc_server_ogc_api.query_protocol = "OGC API - Features"
    ogc_server_ogc_api.edit_protocol = "OGC API - Features"

    # Layer not attached to any theme, only used to have the OGC server exported in the themes.
    layer_ogc_api_wms = LayerWMS(name="__test_layer_ogc_api_wms", public=True)
    layer_ogc_api_wms.layer = "__test_layer_internal_wms"
    layer_ogc_api_wms.ogc_server = ogc_server_ogc_api

    # Layer not attached to any theme, only used to have the OGC server exported in the themes.
    layer_config_url_wms = LayerWMS(name="__test_layer_config_url_wms", public=True)
    layer_config_url_wms.layer = "__test_layer_config_url_wms"
    layer_config_url_wms.interfaces = [main]
    layer_config_url_wms.ogc_server = ogc_server_config_url

    layer_internal_wms = LayerWMS(name="__test_layer_internal_wms", public=True)
    layer_internal_wms.layer = "__test_layer_internal_wms"
    layer_internal_wms.interfaces = [main, min_levels]
    layer_internal_wms.metadatas = [Metadata("test", "internal_wms")]
    layer_internal_wms.ogc_server = default_ogcserver

    layer_external_wms = LayerWMS(
        name="__test_layer_external_wms",
        layer="ch.swisstopo.dreiecksvermaschung",
        public=True,
    )
    layer_external_wms.interfaces = [main]
    layer_external_wms.metadatas = [Metadata("test", "external_wms")]
    layer_external_wms.ogc_server = ogc_server_external

    layer_wmts = LayerWMTS(name="__test_layer_wmts", public=True)
    layer_wmts.url = "http://example.com/1.0.0/WMTSCapabilities.xml"
    layer_wmts.layer = "map"
    layer_wmts.interfaces = [main, mobile]
    layer_wmts.metadatas = [Metadata("test", "wmts")]
    layer_wmts.dimensions = [Dimension("year", "2015")]

    layer_group_1 = LayerGroup(name="__test_layer_group_1")
    layer_group_1.children = [layer_internal_wms, layer_external_wms, layer_wmts]
    layer_group_1.metadatas = [Metadata("test", "group_1")]

    layer_group_2 = LayerGroup(name="__test_layer_group_2")
    layer_group_2.children = [layer_wmts, layer_internal_wms, layer_external_wms]

    layer_group_3 = LayerGroup(name="__test_layer_group_3")
    layer_group_3.children = [layer_wmts, layer_internal_wms, layer_external_wms]

    layer_group_4 = LayerGroup(name="__test_layer_group_4")
    layer_group_4.children = [layer_group_2]

    theme = Theme(name="__test_theme")
    theme.interfaces = [main, mobile]
    theme.metadatas = [Metadata("test", "theme")]
    theme.children = [layer_group_1, layer_group_2]
    theme_layer = Theme(name="__test_theme_layer")
    theme_layer.interfaces = [min_levels]
    theme_layer.children = [layer_internal_wms]

    functionality1 = Functionality(name="test_name", value="test_value_1")
    functionality2 = Functionality(name="test_name", value="test_value_2")
    theme.functionalities = [functionality1, functionality2]

    dbsession.add_all(
        [
            main,
            mobile,
            min_levels,
            ogc_server_external,
            ogc_server_config_url,
            ogc_server_ogc_api,
            layer_internal_wms,
            layer_external_wms,
            layer_config_url_wms,
            layer_ogc_api_wms,
            layer_wmts,
            layer_group_1,
            layer_group_2,
            layer_group_3,
            layer_group_4,
            theme,
            theme_layer,
            functionality1,
            functionality2,
        ],
    )

    yield None

    dbsession.query(Metadata).delete()
    dbsession.query(Dimension).delete()
    for item in dbsession.query(TreeItem).all():
        dbsession.delete(item)
    dbsession.query(Interface).filter(Interface.name == "main").delete()
    dbsession.query(OGCServer).delete()


#
# viewer view tests
#


def _create_request_obj(params=None, **kwargs):
    if params is None:
        params = {}
    request = create_dummy_request(**kwargs)

    def route_url(name, _query=None, **kwargs):
        if name == "mapserverproxy_ogcapi_mapserver_root":
            url = f"http://localhost/ci/mapserv_proxy/{kwargs['ogcserver']}/ogcapi"
        else:
            del name  # Unused
            assert not kwargs
            url = "http://localhost/ci/mapserv"
        if not _query:
            return url
        return url + "?" + "&".join(["=".join(i) for i in list(_query.items())])

    request.route_url = route_url
    request.params = params

    return request


def _create_theme_obj(**kwargs):
    from c2cgeoportal_geoportal.views.theme import Theme

    kwargs["additional_settings"] = {
        "admin_interface": {"available_metadata": [{"name": "test"}]},
        "servers": {
            "internal": "http://localhost/",
            "local": "https://www.example.com/",
            "mapserver": "http://mapserver:8383/",
        },
    }
    return Theme(_create_request_obj(**kwargs))


def _only_name(item, attribute="name"):
    result = {}

    if attribute in item:
        result[attribute] = item[attribute]

    if "children" in item:
        result["children"] = [_only_name(i, attribute) for i in item["children"]]

    return result


def _get_filtered_errors(themes):
    print(themes["errors"])
    return {
        e
        for e in themes["errors"]
        if e != "The layer '' (__test_layer_external_wms) is not defined in WMS capabilities"
        and not e.startswith("Unable to get DescribeFeatureType from URL ")
    }


@pytest.mark.usefixtures("dbsession", "transact", "themes_setup")
def test_group(dbsession, transact, themes_setup) -> None:
    theme_view = _create_theme_obj(params={"group": "__test_layer_group_3"})
    themes = theme_view.themes()
    assert _get_filtered_errors(themes) == set()
    assert _only_name(themes["group"]) == {
        "name": "__test_layer_group_3",
        # order is important
        "children": [
            {"name": "__test_layer_wmts"},
            {"name": "__test_layer_internal_wms"},
            {"name": "__test_layer_external_wms"},
        ],
    }

    theme_view = _create_theme_obj(params={"group": "__test_layer_group_4"})
    themes = theme_view.themes()
    assert _get_filtered_errors(themes) == set()
    assert _only_name(themes["group"]) == {
        "name": "__test_layer_group_4",
        "children": [
            {
                "name": "__test_layer_group_2",
                # order is important
                "children": [
                    {"name": "__test_layer_wmts"},
                    {"name": "__test_layer_internal_wms"},
                    {"name": "__test_layer_external_wms"},
                ],
            },
        ],
    }


@pytest.mark.usefixtures("dbsession", "transact", "themes_setup")
def test_group_update(dbsession, transact, themes_setup) -> None:
    from c2cgeoportal_commons.models.main import LayerGroup

    layer_group_3 = dbsession.query(LayerGroup).filter(LayerGroup.name == "__test_layer_group_3").one()
    layer_group_3.children = layer_group_3.children[:-1]
    transact.commit()

    theme_view = _create_theme_obj(params={"group": "__test_layer_group_3"})
    themes = theme_view.themes()
    assert _get_filtered_errors(themes) == set()
    assert _only_name(themes["group"]) == {
        "name": "__test_layer_group_3",
        # order is important
        "children": [{"name": "__test_layer_wmts"}, {"name": "__test_layer_internal_wms"}],
    }


@pytest.mark.usefixtures("dbsession", "transact", "themes_setup")
def test_min_levels(dbsession, transact, themes_setup) -> None:
    theme_view = _create_theme_obj(params={"interface": "min_levels"})
    themes = theme_view.themes()
    assert _get_filtered_errors(themes) == {
        "The Layer '__test_layer_internal_wms' cannot be directly in the theme '__test_theme_layer' (0/1).",
    }

    theme_view = _create_theme_obj(params={"min_levels": "2"})
    themes = theme_view.themes()
    assert _get_filtered_errors(themes) == {
        "The Layer '__test_theme/__test_layer_group_1/__test_layer_internal_wms' is under indented (1/2).",
        "The Layer '__test_theme/__test_layer_group_1/__test_layer_wmts' is under indented (1/2).",
        "The Layer '__test_theme/__test_layer_group_2/__test_layer_external_wms' is under indented (1/2).",
        "The Layer '__test_theme/__test_layer_group_2/__test_layer_internal_wms' is under indented (1/2).",
        "The Layer '__test_theme/__test_layer_group_1/__test_layer_external_wms' is under indented (1/2).",
        "The Layer '__test_theme/__test_layer_group_2/__test_layer_wmts' is under indented (1/2).",
    }


@pytest.mark.usefixtures("dbsession", "transact", "themes_setup")
def test_theme_layer(dbsession, transact, themes_setup) -> None:
    theme_view = _create_theme_obj(params={"interface": "min_levels", "min_levels": "0"})
    themes = theme_view.themes()
    assert _get_filtered_errors(themes) == set()
    assert [_only_name(t) for t in themes["themes"]] == [
        {"name": "__test_theme_layer", "children": [{"name": "__test_layer_internal_wms"}]},
    ]


@pytest.mark.usefixtures("dbsession", "transact", "themes_setup")
def test_interface(dbsession, transact, themes_setup) -> None:
    theme_view = _create_theme_obj(params={"interface": "mobile"})
    themes = theme_view.themes()
    assert _get_filtered_errors(themes) == set()
    assert [_only_name(t) for t in themes["themes"]] == [
        {
            "name": "__test_theme",
            "children": [
                {"name": "__test_layer_group_1", "children": [{"name": "__test_layer_wmts"}]},
                {"name": "__test_layer_group_2", "children": [{"name": "__test_layer_wmts"}]},
            ],
        },
    ]


@pytest.mark.usefixtures("dbsession", "transact", "themes_setup")
def test_metadata(dbsession, transact, themes_setup) -> None:
    theme_view = _create_theme_obj()
    themes = theme_view.themes()
    assert _get_filtered_errors(themes) == set()
    assert [_only_name(t, "metadata") for t in themes["themes"]] == [
        {
            "metadata": {"test": "theme"},
            "children": [
                {
                    "metadata": {"test": "group_1"},
                    # order is important
                    "children": [
                        {"metadata": {"test": "internal_wms"}},
                        {"metadata": {"test": "external_wms"}},
                        {"metadata": {"test": "wmts"}},
                    ],
                },
                {
                    "metadata": {},
                    # order is important
                    "children": [
                        {"metadata": {"test": "wmts"}},
                        {"metadata": {"test": "internal_wms"}},
                        {"metadata": {"test": "external_wms"}},
                    ],
                },
            ],
        },
    ]


@pytest.mark.usefixtures("dbsession", "transact", "themes_setup")
def test_ogc_server(dbsession, transact, themes_setup) -> None:
    theme_view = _create_theme_obj()

    themes = theme_view.themes()
    themes["ogcServers"]["__test_ogc_server"]["attributes"] = {}
    themes["ogcServers"]["__test_ogc_server_chtopo"]["attributes"] = {}
    assert _get_filtered_errors(themes) == set()
    assert themes["ogcServers"] == {
        "__test_ogc_server": {
            "attributes": {},
            "credential": True,
            "imageType": "image/png",
            "isSingleTile": False,
            "namespace": "http://mapserver.gis.umn.edu/mapserver",
            "type": "mapserver",
            "url": "http://localhost/ci/mapserv?ogcserver=__test_ogc_server",
            "urlWfs": "http://localhost/ci/mapserv?ogcserver=__test_ogc_server",
            "uses": {
                "edit": {
                    "protocol": "OGC API - Features",
                    "url": "http://localhost/ci/mapserv_proxy/__test_ogc_server/ogcapi?ogcserver_type=edit",
                },
                "map": {
                    "protocol": "WMS",
                    "url": "http://localhost/ci/mapserv?ogcserver=__test_ogc_server&ogcserver_type=map",
                },
                "query": {
                    "protocol": "WFS/GetFeature",
                    "url": "http://localhost/ci/mapserv?ogcserver=__test_ogc_server&ogcserver_type=query",
                },
            },
            "wfsSupport": True,
        },
        "__test_ogc_server_chtopo": {
            "attributes": {},
            "credential": False,
            "imageType": "image/jpeg",
            "isSingleTile": False,
            "namespace": None,
            "type": "mapserver",
            "url": "https://wms.geo.admin.ch/",
            "urlWfs": "https://wms.geo.admin.ch/",
            "uses": {
                "edit": {
                    "protocol": "OGC API - Features",
                    "url": "https://wms.geo.admin.ch/edit",
                },
                "map": {
                    "protocol": "WMS",
                    "url": "https://wms.geo.admin.ch/",
                },
                "query": {
                    "protocol": "WMS/GetFeatureInfo",
                    "url": "https://wms.geo.admin.ch/query",
                },
            },
            "wfsSupport": False,
        },
        "__test_ogc_server_config_url": {
            "attributes": None,
            "credential": False,
            "imageType": "image/png",
            "isSingleTile": False,
            "namespace": None,
            "type": "mapserver",
            "url": "http://mapserver:8383/mapserv_proxy/Map?map=Map",
            "urlWfs": "http://mapserver:8383/mapserv_proxy/Map?map=Map",
            "uses": {
                "edit": {
                    "protocol": "OGC API - Features",
                    "url": "http://mapserver:8383/mapserv_proxy/Map/ogcapi?map=Edit",
                },
                "map": {
                    "protocol": "WMS",
                    "url": "http://mapserver:8383/mapserv_proxy/Map?map=Map",
                },
                "query": {
                    "protocol": "WFS/GetFeature",
                    "url": "http://mapserver:8383/mapserv_proxy/Map?map=Query",
                },
            },
            "wfsSupport": False,
        },
        "__test_ogc_server_ogc_api": {
            "attributes": None,
            "credential": True,
            "imageType": "image/png",
            "isSingleTile": False,
            "namespace": None,
            "type": "mapserver",
            "url": "http://localhost/ci/mapserv?ogcserver=__test_ogc_server_ogc_api",
            "urlWfs": "http://localhost/ci/mapserv?ogcserver=__test_ogc_server_ogc_api",
            "uses": {
                # With the OGC API protocols and no URL defined for the uses, the URLs are the OGC
                # API paths of the proxy, without the WMS/WFS style parameters.
                "edit": {
                    "protocol": "OGC API - Features",
                    "url": "http://localhost/ci/mapserv_proxy/__test_ogc_server_ogc_api/ogcapi",
                },
                "map": {
                    "protocol": "OGC API - Maps",
                    "url": "http://localhost/ci/mapserv_proxy/__test_ogc_server_ogc_api/ogcapi"
                    "?ogcserver_type=map",
                },
                "query": {
                    "protocol": "OGC API - Features",
                    "url": "http://localhost/ci/mapserv_proxy/__test_ogc_server_ogc_api/ogcapi",
                },
            },
            "wfsSupport": False,
        },
    }
    # The internal `config://` schema should never be exposed to the client.
    assert "config://" not in json.dumps(themes["ogcServers"])
    assert [_only_name(t, "ogcServer") for t in themes["themes"]] == [
        {
            "children": [
                {
                    # order is important
                    "children": [
                        {"ogcServer": "__test_ogc_server"},
                        {"ogcServer": "__test_ogc_server_chtopo"},
                        {},
                    ],
                },
                {
                    # order is important
                    "children": [
                        {},
                        {"ogcServer": "__test_ogc_server"},
                        {"ogcServer": "__test_ogc_server_chtopo"},
                    ],
                },
            ],
        },
    ]


@pytest.mark.usefixtures("dbsession", "transact", "themes_setup")
def test_dimensions(dbsession, transact, themes_setup) -> None:
    theme_view = _create_theme_obj(params={"group": "__test_layer_group_3"})
    themes = theme_view.themes()
    assert _get_filtered_errors(themes) == set()
    assert _only_name(themes["group"], "dimensions") == {
        # order is important
        "children": [{"dimensions": {"year": "2015"}}, {"dimensions": {}}, {"dimensions": {}}],
    }


@pytest.mark.usefixtures("dbsession", "transact", "themes_setup")
def test_background(dbsession, transact, themes_setup) -> None:
    theme_view = _create_theme_obj(params={"background": "__test_layer_group_3", "set": "background"})
    themes = theme_view.themes()
    assert _get_filtered_errors(themes) == set()
    # order is important
    assert [_only_name(e) for e in themes["background_layers"]] == [
        {"name": "__test_layer_wmts"},
        {"name": "__test_layer_internal_wms"},
        {"name": "__test_layer_external_wms"},
    ]
