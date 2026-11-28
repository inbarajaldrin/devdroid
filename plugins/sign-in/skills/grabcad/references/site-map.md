GrabCAD Community starts at `https://grabcad.com/library`. Search uses the observed library UI with
`query`, `page`, `sort=recent` and `time=all_time`. Cards show title, contributor, software labels,
thumbnail and model URL. Software labels describe the upload; the file tree determines formats.

The rendered search UI reads `/community/api/v1/models` with a POST payload containing exactly
`sort`, `time`, `query`, `page` and `per_page`. The pinned adapter recognizes that request only for
its current query and page, with `recent`, `all_time` and the observed default or a bounded page size. This knowledge belongs
to the adapter; the engine has no route or payload rules for GrabCAD.

A model is `/library/SLUG`, optionally `/details` and an observed `folder_id=NUMBER`. Other routes,
fragments, query parameters and off-site model URLs are refused. File and folder rows come from
the rendered file tree. Folder breadcrumbs confirm each descent. The model listing reports title,
description, contributor link, details and preview images as well as the current files and folders.

Selecting an exact filename opens that row's menu and marks its one visible Download action. The
following `sign-in download --adapter grabcad` transfers that very tab to a browser lease. It clicks
the prepared action, checks the browser's offered filename, and saves provenance from the listing.
Do not guess download endpoints or IDs. A changed menu or ambiguous file selection must stop.

The account control or logout form establishes signed-in UI. Login links, challenge titles and an
unavailable authenticated UI are human gates. No request changes transport to bypass those gates.
