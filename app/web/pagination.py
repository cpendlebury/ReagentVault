"""Pagination helper for the ReagentVault web UI.

Role: turns the ``page`` query parameter and a total count into the slice
bounds and the previous and next links of a list page.

Direction of control: list routes count the matching rows, call this helper,
then query the page slice with limit and offset.

Known gaps: only the web lists paginate. The JSON API still returns full
collections, so scripts are unaffected.
"""

from math import ceil

from flask import request, url_for

# Rows per page for every web list. A lab table stays readable and the query
# stays small.
DEFAULT_PER_PAGE = 25


def pagination_for(total: int, per_page: int = DEFAULT_PER_PAGE) -> dict:
    """Build the page state of a list page from a total count.

    The page parameter is read from the request and clamped to the valid
    range, so an out of range page shows the first or last page rather than an
    empty table. The links keep every other query parameter of the request,
    so filters survive paging.

    :param total: total number of rows matching the list filters.
    :param per_page: rows per page, 25 by default.
    :return: dictionary with page, pages, per_page, total, offset, prev_url,
        and next_url; the urls are None at the ends.
    """
    page = request.args.get("page", 1, type=int) or 1
    pages = max(1, ceil(total / per_page)) if total else 1
    page = min(max(page, 1), pages)

    def page_url(target: int) -> str:
        args = request.args.to_dict()
        args["page"] = target
        return url_for(request.endpoint, **(request.view_args or {}), **args)

    return {
        "page": page,
        "pages": pages,
        "per_page": per_page,
        "total": total,
        "offset": (page - 1) * per_page,
        "prev_url": page_url(page - 1) if page > 1 else None,
        "next_url": page_url(page + 1) if page < pages else None,
    }
