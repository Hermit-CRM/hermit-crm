# Copyright 2026 Gijs Bos
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Web routes that live outside `create_app` in web.py, one module per feature.

Each module has `router = APIRouter()`; `create_app` calls `register(app)` once,
after its own routes, so a route here never shadows one there. A route reaches the
shared objects (store, render, check_csrf, ...) through `_ctx.ctx(request)`.
Every module is registered here up front, so feature work never edits this file.
"""

from __future__ import annotations

from fastapi import FastAPI

from . import assist, capture, jobs, live, live_sync, mailboxes, search, sequences, today

ROUTERS = (today.router, search.router, jobs.router, live.router, capture.router,
           assist.router, live_sync.router, sequences.router, mailboxes.router)


def register(app: FastAPI) -> None:
    for router in ROUTERS:
        app.include_router(router)
