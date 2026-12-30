# Copyright (c) 2026, Camptocamp SA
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
# ON ANY THEORY OF LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING
# IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY
# OF SUCH DAMAGE.

# The views and conclusions contained in the software and documentation are those
# of the authors and should not be interpreted as representing official policies,
# either expressed or implied, of the FreeBSD Project.

# pylint: disable=missing-docstring

from unittest import TestCase

from c2cgeoportal_geoportal.views import restrict_headers


class TestRestrictHeaders(TestCase):
    def test_no_filters(self) -> None:
        headers = {"Content-Type": "application/json", "Sec-Username": "__test_user1"}
        assert restrict_headers(dict(headers), [], []) == headers

    def test_whitelist_case_insensitive(self) -> None:
        # The proxy identity headers can be kept in lowercase or in title case depending on
        # the header dictionary and of the code that set them, the whitelist is configured
        # with the title case names
        headers = {
            "Content-Type": "application/json",
            "sec-username": "__test_user1",
            "sec-roles": "__test_role1",
        }
        assert restrict_headers(dict(headers), ["Content-Type", "Sec-Username", "Sec-Roles"], []) == headers

    def test_blacklist_case_insensitive(self) -> None:
        headers = {"Content-Type": "application/json", "X-Internal": "value"}
        assert restrict_headers(dict(headers), [], ["x-INTERNAL"]) == {"Content-Type": "application/json"}
