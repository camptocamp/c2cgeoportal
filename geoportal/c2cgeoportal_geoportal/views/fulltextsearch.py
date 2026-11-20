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

import re
from typing import TYPE_CHECKING, Any

import sqlalchemy.orm.query
from geoalchemy2.shape import to_shape
from geojson import Feature, FeatureCollection
from pyramid.httpexceptions import HTTPBadRequest, HTTPInternalServerError
from pyramid.view import view_config
from sqlalchemy import ColumnElement, and_, desc, func, or_

from c2cgeoportal_commons.models import DBSession
from c2cgeoportal_commons.models.main import FullTextSearch, Interface
from c2cgeoportal_geoportal import locale_negotiator
from c2cgeoportal_geoportal.lib import get_roles_id
from c2cgeoportal_geoportal.lib.caching import get_region
from c2cgeoportal_geoportal.lib.common_headers import Cache, set_common_headers
from c2cgeoportal_geoportal.lib.fulltextsearch import Normalize

CACHE_REGION = get_region("std")
IGNORED_CHARS_RE = re.compile(r"[()&|!:<>\t]")
IGNORED_STARTUP_CHARS_RE = re.compile(r"^[']*")

if TYPE_CHECKING:
    import pyramid.request

    _Result = sqlalchemy.orm.query.RowReturningQuery[tuple[Any, Any, Any, Any, Any, Any]]
else:
    _Result = sqlalchemy.orm.query.RowReturningQuery


class FullTextSearchView:
    """All the full-text search view."""

    def __init__(self, request: pyramid.request.Request) -> None:
        self.request = request
        set_common_headers(request, "fulltextsearch", Cache.PUBLIC_NO)
        self.settings = request.registry.settings.get("fulltextsearch", {})
        self.languages = self.settings.get("languages", {})
        self.fts_normalizer = Normalize(self.settings)

    @staticmethod
    @CACHE_REGION.cache_on_arguments()
    def _get_interface_ids(interface: str) -> tuple[int, ...]:
        """Get the IDs of all the interfaces with the given name (the name is not unique)."""
        assert DBSession is not None

        return tuple(
            interface_id for (interface_id,) in DBSession.query(Interface.id).filter_by(name=interface).all()
        )

    def _get_user_filter(self) -> ColumnElement[bool]:
        """Get the filter on the entries visible by the current user."""
        if self.request.user is None:
            return or_(
                FullTextSearch.public.is_(True),
                FullTextSearch.role_id.in_(get_roles_id(self.request)),
            )
        return or_(
            FullTextSearch.public.is_(True),
            FullTextSearch.role_id.is_(None),
            FullTextSearch.role_id.in_(get_roles_id(self.request)),
        )

    def _get_interface_filter(self) -> ColumnElement[bool]:
        """Get the filter on the interface requested by the user."""
        if "interface" in self.request.params:
            interface_ids = self._get_interface_ids(self.request.params["interface"])
            if not interface_ids:
                raise HTTPBadRequest(detail="unknown interface")
            return or_(
                FullTextSearch.interface_id.is_(None),
                FullTextSearch.interface_id.in_(interface_ids),
            )
        interface_filter: ColumnElement[bool] = FullTextSearch.interface_id.is_(None)
        return interface_filter

    @staticmethod
    def _get_lang_filter(lang: str) -> ColumnElement[bool]:
        """Get the filter on the language used by the user."""
        return or_(FullTextSearch.lang.is_(None), FullTextSearch.lang == lang)

    @view_config(route_name="fulltextsearch", renderer="geojson")  # type: ignore[untyped-decorator]
    def fulltextsearch(self) -> FeatureCollection:
        assert DBSession is not None

        lang = locale_negotiator(self.request)

        try:
            language = self.languages[lang]
        except KeyError:
            return HTTPInternalServerError(detail=f"{lang!s} not defined in languages")

        if "query" not in self.request.params:
            return HTTPBadRequest(detail="no query")
        terms = self.fts_normalizer(self.request.params.get("query"))

        maxlimit = self.settings.get("maxlimit", 200)

        try:
            limit = int(self.request.params.get("limit", self.settings.get("defaultlimit", 30)))
        except ValueError:
            return HTTPBadRequest(detail="limit value is incorrect")
        limit = min(limit, maxlimit)

        try:
            partitionlimit = int(self.request.params.get("partitionlimit", 0))
        except ValueError:
            return HTTPBadRequest(detail="partitionlimit value is incorrect")
        partitionlimit = min(partitionlimit, maxlimit)

        terms_array = [
            IGNORED_STARTUP_CHARS_RE.sub("", elem) for elem in IGNORED_CHARS_RE.sub(" ", terms).split(" ")
        ]
        terms_ts = "&".join(w + ":*" for w in terms_array if w != "")
        _filter: ColumnElement[bool] = FullTextSearch.ts.op("@@")(func.to_tsquery(language, terms_ts))
        _filter = and_(
            _filter,
            self._get_user_filter(),
            self._get_interface_filter(),
            self._get_lang_filter(lang),
        )

        null_category = self.request.params.get("null_category", "false").lower() in ("true", "1", "yes")
        if "categories" in self.request.params:
            categories = [c.strip() for c in self.request.params["categories"].split(",") if c.strip() != ""]
            if null_category:
                _filter = and_(
                    _filter,
                    or_(
                        FullTextSearch.layer_name.in_(categories),
                        FullTextSearch.layer_name.is_(None),
                    ),
                )
            else:
                _filter = and_(_filter, FullTextSearch.layer_name.in_(categories))
        elif null_category:
            _filter = and_(_filter, FullTextSearch.layer_name.is_(None))

        rank_system = self.request.params.get("ranksystem")
        if rank_system == "ts_rank_cd":
            # The numbers used in ts_rank_cd() below indicate a normalization method.
            # Several normalization methods can be combined using |.
            # 2 divides the rank by the document length
            # 8 divides the rank by the number of unique words in document
            # By combining them, shorter results seem to be preferred over longer ones
            # with the same ratio of matching words. But this relies only on testing it
            # and on some assumptions about how it might be calculated
            # (the normalization is applied two times with the combination of 2 and 8,
            # so the effect on at least the one-word-results is therefore stronger).
            rank = func.ts_rank_cd(FullTextSearch.ts, func.to_tsquery(language, terms_ts), 2 | 8)
        else:
            # Use similarity ranking system from module pg_trgm.
            rank = func.similarity(FullTextSearch.label, terms)

        query: sqlalchemy.orm.query.Query[FullTextSearch] | _Result
        if partitionlimit:
            # Here we want to partition the search results based on
            # layer_name and limit each partition.
            row_number = (
                func.row_number()
                .over(
                    partition_by=FullTextSearch.layer_name,
                    order_by=(
                        desc(rank),
                        FullTextSearch.label,
                        FullTextSearch.layer_name,
                    ),
                )
                .label("row_number")
            )
            sub_query = (
                DBSession.query(FullTextSearch)
                .add_columns(row_number)
                .filter(_filter)
                .distinct(FullTextSearch.label, FullTextSearch.layer_name, rank)
                .subquery()
            )
            query = DBSession.query(
                sub_query.c.id,
                sub_query.c.label,
                sub_query.c.params,
                sub_query.c.layer_name,
                sub_query.c.the_geom,
                sub_query.c.actions,
            )
            query = query.filter(sub_query.c.row_number <= partitionlimit)
        else:
            query = DBSession.query(FullTextSearch).filter(_filter)
            query = query.distinct(FullTextSearch.label, FullTextSearch.layer_name, rank)
            query = query.order_by(FullTextSearch.label, FullTextSearch.layer_name, desc(rank))

        query = query.limit(limit)
        objects = query.all()

        features = []
        for o in objects:
            properties = {"label": o.label}
            if o.layer_name is not None:
                properties["layer_name"] = o.layer_name
            if o.params is not None:
                properties["params"] = o.params
            if o.actions is not None:
                properties["actions"] = o.actions
            if o.actions is None and o.layer_name is not None:
                properties["actions"] = [{"action": "add_layer", "data": o.layer_name}]

            if o.the_geom is not None:
                geom = to_shape(o.the_geom)
                feature = Feature(id=o.id, geometry=geom, properties=properties, bbox=geom.bounds)
                features.append(feature)
            else:
                feature = Feature(id=o.id, properties=properties)
                features.append(feature)

        return FeatureCollection(features)

    @view_config(route_name="fulltextsearch_capabilities", renderer="fast_json")  # type: ignore[untyped-decorator]
    def capabilities(self) -> dict[str, Any]:
        """Full text search capabilities."""
        assert DBSession is not None

        lang = locale_negotiator(self.request)
        _filter = and_(
            self._get_user_filter(),
            self._get_interface_filter(),
            self._get_lang_filter(lang),
        )
        categories = [
            category[0]
            for category in (
                DBSession.query(FullTextSearch.layer_name)
                .distinct(FullTextSearch.layer_name)
                .filter(_filter)
                .order_by(FullTextSearch.layer_name)
                .all()
            )
            if category[0] is not None
        ]
        return {"categories": categories}
