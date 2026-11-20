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


from unittest import TestCase

import webob.acceptparse
from pyramid import testing
from pyramid.response import Response

from tests.functional import create_dummy_request
from tests.functional import setup_common as setup_module  # noqa
from tests.functional import teardown_common as teardown_module  # noqa


class TestFulltextsearchView(TestCase):
    def setup_method(self, _) -> None:
        import transaction
        from geoalchemy2 import WKTElement
        from sqlalchemy import func

        from c2cgeoportal_commons.models import DBSession
        from c2cgeoportal_commons.models.main import FullTextSearch, Interface, Role
        from c2cgeoportal_commons.models.static import User

        DBSession.query(User).delete()
        DBSession.query(Role).delete()
        DBSession.query(FullTextSearch).delete()

        role1 = Role(name="__test_role1", description="__test_role1")
        user1 = User(username="__test_user1", password="__test_user1", settings_role=role1, roles=[role1])

        role2 = Role(name="__test_role2", description="__test_role2")
        user2 = User(username="__test_user2", password="__test_user2", settings_role=role2, roles=[role2])

        role_anonymous = Role(name="anonymous", description="All anonymous users")
        role_intranet = Role(name="intranet", description="All intranet users")
        role_registered = Role(name="registered", description="All registered users")

        entry1 = FullTextSearch()
        entry1.label = "label1"
        entry1.layer_name = "layer1"
        entry1.ts = func.to_tsvector("french", "soleil travail")
        entry1.the_geom = WKTElement("POINT(-90 -45)", 21781)
        entry1.public = True

        entry2 = FullTextSearch()
        entry2.label = "label2"
        entry2.layer_name = "layer2"
        entry2.ts = func.to_tsvector("french", "pluie semaine")
        entry2.the_geom = WKTElement("POINT(-90 -45)", 21781)
        entry2.public = False

        entry3 = FullTextSearch()
        entry3.label = "label3"
        entry3.layer_name = "layer3"
        entry3.ts = func.to_tsvector("french", "vent neige")
        entry3.the_geom = WKTElement("POINT(-90 -45)", 21781)
        entry3.public = False
        entry3.role = role2

        entry4 = FullTextSearch()
        entry4.label = "label4"
        entry4.layer_name = "layer1"
        entry4.ts = func.to_tsvector("french", "soleil travail")
        entry4.the_geom = WKTElement("POINT(-90 -45)", 21781)
        entry4.public = True

        entry5 = FullTextSearch()
        entry5.label = "label5"
        entry5.ts = func.to_tsvector("french", "lausanne")
        entry5.public = True
        entry5.params = {"floor": 5}
        entry5.actions = [{"action": "add_layer", "data": "layer1"}]

        entry6 = FullTextSearch()
        entry6.label = "label6"
        entry6.ts = func.to_tsvector("french", "lausanne")
        entry6.interface = Interface("main")
        entry6.public = True

        # To test the similarity ranking method
        entry7 = FullTextSearch()
        entry7.label = "A 7 simi"
        entry7.ts = func.to_tsvector("french", "A 7 simi")
        entry7.public = True

        entry70 = FullTextSearch()
        entry70.label = "A 70 simi"
        entry70.ts = func.to_tsvector("french", "A 70 simi")
        entry70.public = True

        entry71 = FullTextSearch()
        entry71.label = "A 71 simi"
        entry71.ts = func.to_tsvector("french", "A 71 simi")
        entry71.public = True

        entry72 = FullTextSearch()
        entry72.label = "Registered"
        entry72.ts = func.to_tsvector("french", "Registered")
        entry72.public = False
        entry72.role = role_registered

        DBSession.add_all(
            [
                user1,
                user2,
                role1,
                role2,
                role_anonymous,
                role_intranet,
                role_registered,
                entry1,
                entry2,
                entry3,
                entry4,
                entry5,
                entry6,
                entry70,
                entry71,
                entry72,
                entry7,
            ],
        )
        transaction.commit()

    def teardown_method(self, _) -> None:
        testing.tearDown()

        import transaction

        from c2cgeoportal_commons.models import DBSession
        from c2cgeoportal_commons.models.main import FullTextSearch, Interface, Role
        from c2cgeoportal_commons.models.static import User

        DBSession.query(User).delete()
        DBSession.query(Role).delete()
        DBSession.query(FullTextSearch).delete()

        DBSession.query(Interface).filter(Interface.name == "main").delete()

        transaction.commit()

    @staticmethod
    def _create_dummy_request(username=None, params=None):
        from c2cgeoportal_commons.models import DBSession
        from c2cgeoportal_commons.models.static import User

        request = create_dummy_request(
            {"fulltextsearch": {"languages": {"fr": "french", "en": "english", "de": "german"}}},
            params=params,
        )
        request.response = Response()
        request.user = None
        if username:
            request.user = DBSession.query(User).filter_by(username=username).one()
        return request

    def test_no_default_laguage(self) -> None:
        from pyramid.httpexceptions import HTTPInternalServerError

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request()
        del request.registry.settings["default_locale_name"]
        request.accept_language = webob.acceptparse.create_accept_language_header("es")

        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, HTTPInternalServerError)

    def test_unknown_laguage(self) -> None:
        from pyramid.httpexceptions import HTTPInternalServerError

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request()
        request.registry.settings["default_locale_name"] = "it"
        request.accept_language = webob.acceptparse.create_accept_language_header("es")
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, HTTPInternalServerError)

    def test_badrequest_noquery(self) -> None:
        from pyramid.httpexceptions import HTTPBadRequest

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request()
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, HTTPBadRequest)

    def test_badrequest_limit(self) -> None:
        from pyramid.httpexceptions import HTTPBadRequest

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request(params={"query": "text", "limit": "bad"})
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, HTTPBadRequest)

    def test_badrequest_partitionlimit(self) -> None:
        from pyramid.httpexceptions import HTTPBadRequest

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request(params={"query": "text", "partitionlimit": "bad"})
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, HTTPBadRequest)

    def test_interfaces_with_same_name(self) -> None:
        import transaction
        from geojson.feature import FeatureCollection
        from sqlalchemy import func

        from c2cgeoportal_commons.models import DBSession
        from c2cgeoportal_commons.models.main import FullTextSearch, Interface
        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        assert len(DBSession.query(Interface).filter_by(name="main").all()) == 1

        # The interface name is not unique, add a second interface with the same name
        entry_iface2 = FullTextSearch()
        entry_iface2.label = "label_iface2"
        entry_iface2.layer_name = "layer_iface2"
        entry_iface2.ts = func.to_tsvector("french", "lausanne")
        entry_iface2.interface = Interface("main")
        entry_iface2.public = True

        DBSession.add(entry_iface2)
        transaction.commit()

        # The entries of all the interfaces with the requested name are returned
        request = self._create_dummy_request(params={"query": "lausanne", "limit": 10, "interface": "main"})
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        assert {feature.properties["label"] for feature in response.features} == {
            "label5",
            "label6",
            "label_iface2",
        }

        request = self._create_dummy_request(params={"interface": "main"})
        fts = FullTextSearchView(request)
        response = fts.capabilities()
        assert "layer_iface2" in response["categories"]

    def test_badrequest_unknown_interface(self) -> None:
        import pytest
        from pyramid.httpexceptions import HTTPBadRequest

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request(params={"query": "lausanne", "interface": "unknown"})
        fts = FullTextSearchView(request)
        with pytest.raises(HTTPBadRequest):
            fts.fulltextsearch()

    def test_limit(self) -> None:
        from geojson.feature import FeatureCollection

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request(params={"query": "tra sol", "limit": 1})
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        assert len(response.features) == 1
        assert response.features[0].properties["label"] == "label1"
        assert response.features[0].properties["layer_name"] == "layer1"

    def test_toobig_limit(self) -> None:
        from geojson.feature import FeatureCollection

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request(params={"query": "tra sol", "limit": 2000})
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        assert len(response.features) == 2
        assert response.features[0].properties["label"] == "label1"
        assert response.features[0].properties["layer_name"] == "layer1"
        assert response.features[1].properties["label"] == "label4"
        assert response.features[1].properties["layer_name"] == "layer1"

    def test_toobig_partitionlimit(self) -> None:
        from geojson.feature import FeatureCollection

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request(params={"query": "tra sol", "partitionlimit": 2000})
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        assert len(response.features) == 2
        assert response.features[0].properties["label"] == "label1"
        assert response.features[0].properties["layer_name"] == "layer1"
        assert response.features[1].properties["label"] == "label4"
        assert response.features[1].properties["layer_name"] == "layer1"

    def test_match(self) -> None:
        from geojson.feature import FeatureCollection

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request(params={"query": "tra sol", "limit": 40})
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        assert len(response.features) == 2
        assert response.features[0].properties["label"] == "label1"
        assert response.features[0].properties["layer_name"] == "layer1"
        assert response.features[1].properties["label"] == "label4"
        assert response.features[1].properties["layer_name"] == "layer1"

    def test_nomatch(self) -> None:
        from geojson.feature import FeatureCollection

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request(params={"query": "foo"})
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        assert len(response.features) == 0

    def test_private_nomatch(self) -> None:
        from geojson.feature import FeatureCollection

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request(params={"query": "pl sem", "limit": 40})
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        assert len(response.features) == 0

    def test_private_match(self) -> None:
        from geojson.feature import FeatureCollection

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request(params={"query": "pl sem", "limit": 40}, username="__test_user1")
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        assert len(response.features) == 1
        assert response.features[0].properties["label"] == "label2"
        assert response.features[0].properties["layer_name"] == "layer2"

    def test_private_with_role_nomatch(self) -> None:
        from geojson.feature import FeatureCollection

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request(
            params={"query": "ven nei", "limit": 40},
            username="__test_user1",
        )
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        assert len(response.features) == 0

    def test_private_with_role_match(self) -> None:
        from geojson.feature import FeatureCollection

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request(
            params={"query": "ven nei", "limit": 40},
            username="__test_user2",
        )
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        assert len(response.features) == 1
        assert response.features[0].properties["label"] == "label3"
        assert response.features[0].properties["layer_name"] == "layer3"

    def test_match_partitionlimit(self) -> None:
        from geojson.feature import FeatureCollection

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request(params={"query": "tra sol", "limit": 40, "partitionlimit": 1})
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        assert len(response.features) == 1
        assert response.features[0].properties["label"] == "label1"
        assert response.features[0].properties["layer_name"] == "layer1"

    def test_params_actions(self) -> None:
        from geojson.feature import FeatureCollection

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request(params={"query": "lausanne", "limit": 10})
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        assert len(response.features) == 1
        assert response.features[0].properties["label"] == "label5"
        assert response.features[0].properties["params"] == {"floor": 5}
        assert response.features[0].properties["actions"] == [{"action": "add_layer", "data": "layer1"}]

    def test_interface(self) -> None:
        from geojson.feature import FeatureCollection

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request(params={"query": "lausanne", "limit": 10, "interface": "main"})
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        assert {feature.properties["label"] for feature in response.features} == {"label5", "label6"}

    def test_rank_order_with_similarity(self) -> None:
        from geojson.feature import FeatureCollection

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request(params={"query": "simi", "limit": 3})
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        assert len(response.features) == 3
        assert response.features[0].properties["label"] == "A 7 simi"
        assert response.features[1].properties["label"] == "A 70 simi"
        assert response.features[2].properties["label"] == "A 71 simi"

    def test_rank_order_with_ts_rank_cd(self) -> None:
        from geojson.feature import FeatureCollection

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request(params={"query": "simi", "limit": 3, "ranksystem": "ts_rank_cd"})
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        assert isinstance(response.features, list)
        assert len(response.features) == 3
        # Order change with new version of PostgreSQL...
        assert [f.properties["label"] for f in response.features] == ["A 7 simi", "A 70 simi", "A 71 simi"]

    def test_extra_quote(self) -> None:
        from geojson.feature import FeatureCollection

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request(params={"query": "tra 'sol"})
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        assert len(response.features) == 2
        assert response.features[0].properties["label"] == "label1"
        assert response.features[0].properties["layer_name"] == "layer1"
        assert response.features[1].properties["label"] == "label4"
        assert response.features[1].properties["layer_name"] == "layer1"

    def test_match_with_newline(self):
        from geojson.feature import FeatureCollection

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request(params={"query": "tra\r\nsol", "limit": 40})
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        self.assertTrue(isinstance(response, FeatureCollection))
        assert len(response.features) == 2
        assert response.features[0].properties["label"] == "label1"
        assert response.features[0].properties["layer_name"] == "layer1"
        assert response.features[1].properties["label"] == "label4"
        assert response.features[1].properties["layer_name"] == "layer1"

    def test_multiline_query_with_punctuation_and_coordinates(self):
        from geojson.feature import FeatureCollection

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request(
            params={
                "query": (
                    "RGX7 MXJ, Nigara, tAMBUNG, Kec. Pademawu, Kabupaten Pamekasan, "
                    "Jawa Timur 69323, Indonesia\n-7.150746/113.514901"
                )
            }
        )
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        self.assertTrue(isinstance(response, FeatureCollection))
        assert len(response.features) == 0

    def test_public_match_registered(self):
        from geojson.feature import FeatureCollection

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request(params={"query": "reg", "limit": 40})
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        self.assertTrue(isinstance(response, FeatureCollection))
        assert len(response.features) == 0

    def test_private_match_registered(self):
        from geojson.feature import FeatureCollection

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request(params={"query": "reg", "limit": 40}, username="__test_user1")
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        self.assertTrue(isinstance(response, FeatureCollection))
        assert len(response.features) == 1
        assert response.features[0].properties["label"] == "Registered"

    def test_categories_filter(self) -> None:
        from geojson.feature import FeatureCollection

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        # Test filtering by category "layer1" - should return results from layer1 only
        request = self._create_dummy_request(params={"query": "tra sol", "limit": 40, "categories": "layer1"})
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        assert len(response.features) == 2
        assert response.features[0].properties["label"] == "label1"
        assert response.features[0].properties["layer_name"] == "layer1"
        assert response.features[1].properties["label"] == "label4"
        assert response.features[1].properties["layer_name"] == "layer1"

        # Test filtering by category "layer2" with authenticated user - should return no results for "tra sol"
        request = self._create_dummy_request(
            params={"query": "tra sol", "limit": 40, "categories": "layer2"},
            username="__test_user1",
        )
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        assert len(response.features) == 0

        # Test filtering by category "layer2" with matching search term
        request = self._create_dummy_request(
            params={"query": "pluie", "limit": 40, "categories": "layer2"},
            username="__test_user1",
        )
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        assert len(response.features) == 1
        assert response.features[0].properties["label"] == "label2"
        assert response.features[0].properties["layer_name"] == "layer2"

    def test_categories_filter_comma_separated(self) -> None:
        from geojson.feature import FeatureCollection

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        # Test filtering by multiple comma-separated categories "layer1,layer2"
        # with authenticated user1 who has access to layer2
        # Query "sol" should match layer1 entries (soleil travail)
        request = self._create_dummy_request(
            params={"query": "sol", "limit": 40, "categories": "layer1,layer2"},
            username="__test_user1",
        )
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        # Should return 2 results from layer1 only (query "sol" only matches layer1)
        assert len(response.features) == 2
        assert all(f.properties["layer_name"] == "layer1" for f in response.features)

        # Test that results from multiple layers are returned when query matches both
        # Query "pluie" matches layer2 content "pluie semaine"
        request = self._create_dummy_request(
            params={"query": "pluie", "limit": 40, "categories": "layer1,layer2"},
            username="__test_user1",
        )
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        # Should return 1 result from layer2
        assert len(response.features) == 1
        assert response.features[0].properties["layer_name"] == "layer2"

        # Test with comma-separated categories including whitespace around commas
        request = self._create_dummy_request(
            params={"query": "pluie", "limit": 40, "categories": "layer1, layer2"},
            username="__test_user1",
        )
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        # Should return 1 result from layer2 (whitespace should be trimmed correctly)
        assert len(response.features) == 1
        assert response.features[0].properties["layer_name"] == "layer2"

        # Test filtering with three comma-separated categories
        request = self._create_dummy_request(
            params={"query": "tra sol", "limit": 40, "categories": "layer1,layer2,layer3"},
            username="__test_user2",
        )
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        # Should return 2 results from layer1 only (query doesn't match layer2 or layer3)
        assert len(response.features) == 2
        assert all(f.properties["layer_name"] == "layer1" for f in response.features)

        # Test edge case: trailing comma should be handled gracefully
        request = self._create_dummy_request(
            params={"query": "pluie", "limit": 40, "categories": "layer2,"},
            username="__test_user1",
        )
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        # Should return 1 result from layer2 (trailing comma should be ignored)
        assert len(response.features) == 1
        assert response.features[0].properties["layer_name"] == "layer2"

    def test_null_category(self) -> None:
        from geojson.feature import FeatureCollection

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        # Scenario 1: categories not set, null_category not set → no category filter, returns all public matches
        request = self._create_dummy_request(params={"query": "tra sol", "limit": 40})
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        assert len(response.features) == 2
        assert all(f.properties["layer_name"] == "layer1" for f in response.features)

        # Scenario 2: categories not set, null_category true → only entries with NULL layer_name
        # "lausanne" matches entry5 (layer_name=None, no interface) and entry6 (layer_name=None, interface=main)
        # Without interface param, only entries with interface_id IS NULL are returned, so only entry5
        request = self._create_dummy_request(
            params={"query": "lausanne", "limit": 40, "null_category": "true"}
        )
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        assert len(response.features) == 1
        assert response.features[0].properties["label"] == "label5"
        assert response.features[0].properties.get("layer_name") is None

        # Scenario 3: categories set, null_category not set → only entries in specified categories
        # "lausanne" matches entry5 (layer_name=None) but categories=layer1 filters it out
        request = self._create_dummy_request(
            params={"query": "lausanne", "limit": 40, "categories": "layer1"}
        )
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        assert len(response.features) == 0

        # Scenario 4: categories set, null_category true → entries in specified categories OR NULL layer_name
        # "lausanne" matches entry5 (layer_name=None) which is included because null_category=true
        request = self._create_dummy_request(
            params={"query": "lausanne", "limit": 40, "categories": "layer1", "null_category": "true"}
        )
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        assert isinstance(response, FeatureCollection)
        assert len(response.features) == 1
        assert response.features[0].properties["label"] == "label5"
        assert response.features[0].properties.get("layer_name") is None

    def test_capabilities(self) -> None:
        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        # Anonymous: only the categories of public entries (entry2 is private without
        # role and entry3 is private with role2, both are excluded)
        request = self._create_dummy_request()
        fts = FullTextSearchView(request)
        response = fts.capabilities()
        assert set(response.keys()) == {"categories"}
        assert set(response["categories"]) == {"layer1"}

        # Registered user1: also the private entries without role (entry2)
        request = self._create_dummy_request(username="__test_user1")
        fts = FullTextSearchView(request)
        response = fts.capabilities()
        assert set(response["categories"]) == {"layer1", "layer2"}

        # Registered user2: also the entries of its role2 (entry3)
        request = self._create_dummy_request(username="__test_user2")
        fts = FullTextSearchView(request)
        response = fts.capabilities()
        assert set(response["categories"]) == {"layer1", "layer2", "layer3"}

    def test_capabilities_lang(self) -> None:
        import transaction
        from sqlalchemy import func

        from c2cgeoportal_commons.models import DBSession
        from c2cgeoportal_commons.models.main import FullTextSearch
        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        entry_fr = FullTextSearch()
        entry_fr.label = "label_fr"
        entry_fr.layer_name = "layer_fr"
        entry_fr.ts = func.to_tsvector("french", "capacities_fr")
        entry_fr.public = True
        entry_fr.lang = "fr"

        entry_en = FullTextSearch()
        entry_en.label = "label_en"
        entry_en.layer_name = "layer_en"
        entry_en.ts = func.to_tsvector("french", "capacities_en")
        entry_en.public = True
        entry_en.lang = "en"

        DBSession.add_all([entry_fr, entry_en])
        transaction.commit()

        # The negotiated language is fr by default
        request = self._create_dummy_request()
        fts = FullTextSearchView(request)
        response = fts.capabilities()
        assert "layer_fr" in response["categories"]
        assert "layer_en" not in response["categories"]
        # Entries without language are always present
        assert "layer1" in response["categories"]

        request = self._create_dummy_request(params={"lang": "en"})
        fts = FullTextSearchView(request)
        response = fts.capabilities()
        assert "layer_en" in response["categories"]
        assert "layer_fr" not in response["categories"]
        assert "layer1" in response["categories"]

    def test_capabilities_interface(self) -> None:
        import transaction
        from sqlalchemy import func

        from c2cgeoportal_commons.models import DBSession
        from c2cgeoportal_commons.models.main import FullTextSearch, Interface
        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        entry_iface = FullTextSearch()
        entry_iface.label = "label_iface"
        entry_iface.layer_name = "layer_iface"
        entry_iface.ts = func.to_tsvector("french", "capacities_iface")
        entry_iface.public = True
        entry_iface.interface = DBSession.query(Interface).filter_by(name="main").one()

        DBSession.add(entry_iface)
        transaction.commit()

        # No interface parameter: only the entries without interface
        request = self._create_dummy_request()
        fts = FullTextSearchView(request)
        response = fts.capabilities()
        assert "layer_iface" not in response["categories"]
        assert "layer1" in response["categories"]

        # interface=main: entries without interface and entries of the main interface
        request = self._create_dummy_request(params={"interface": "main"})
        fts = FullTextSearchView(request)
        response = fts.capabilities()
        assert "layer_iface" in response["categories"]
        assert "layer1" in response["categories"]

    def test_capabilities_unknown_interface(self) -> None:
        import pytest
        from pyramid.httpexceptions import HTTPBadRequest

        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        request = self._create_dummy_request(params={"interface": "unknown"})
        fts = FullTextSearchView(request)
        with pytest.raises(HTTPBadRequest):
            fts.capabilities()

    def test_duplicate_entries(self):
        import transaction
        from geoalchemy2 import WKTElement
        from geojson.feature import FeatureCollection
        from sqlalchemy import func

        from c2cgeoportal_commons.models import DBSession
        from c2cgeoportal_commons.models.main import FullTextSearch
        from c2cgeoportal_geoportal.views.fulltextsearch import FullTextSearchView

        # Add duplicate entries
        entry_dup1 = FullTextSearch()
        entry_dup1.label = "duplicate_label"
        entry_dup1.layer_name = "duplicate_layer"
        entry_dup1.ts = func.to_tsvector("french", "duplicate_test")
        entry_dup1.the_geom = WKTElement("POINT(0 0)", 21781)
        entry_dup1.public = True

        entry_dup2 = FullTextSearch()
        entry_dup2.label = "duplicate_label"
        entry_dup2.layer_name = "duplicate_layer"
        entry_dup2.ts = func.to_tsvector("french", "duplicate_test")
        entry_dup2.the_geom = WKTElement("POINT(1 1)", 21781)
        entry_dup2.public = True

        DBSession.add_all([entry_dup1, entry_dup2])
        transaction.commit()

        # Test with partitionlimit=0
        request = self._create_dummy_request(params={"query": "duplicate_test", "limit": 40})
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        self.assertTrue(isinstance(response, FeatureCollection))
        assert len(response.features) == 1
        assert response.features[0].properties["label"] == "duplicate_label"
        assert response.features[0].properties["layer_name"] == "duplicate_layer"

        # Test with partitionlimit>0
        request = self._create_dummy_request(
            params={"query": "duplicate_test", "limit": 40, "partitionlimit": 1}
        )
        fts = FullTextSearchView(request)
        response = fts.fulltextsearch()
        self.assertTrue(isinstance(response, FeatureCollection))
        assert len(response.features) == 1
        assert response.features[0].properties["label"] == "duplicate_label"
        assert response.features[0].properties["layer_name"] == "duplicate_layer"
