# Third-party notices

- The company-feed scanner (`tools/scan.mjs`) retains code from [career-ops](https://github.com/santifer/career-ops), MIT, copyright 2026 Santiago Fernández de Valderrama. Full notice: `tools/vendor/career_ops/LICENSE`.
- The posting guard retains [ai-job-search](https://github.com/MadsLorentzen/ai-job-search) code at d621ebe63549dffb291edea7f7621cd00e67ddb1, MIT, copyright 2026 Mads Lorentzen. The source and full notice are in `tools/vendor/ai_job_search/`.
- The web interface uses Feather icon paths, [Feather](https://github.com/feathericons/feather), MIT, copyright 2013–2023 Cole Bemis. Full notice: `tools/vendor/feather/LICENSE`.

Search migration test inputs retain user overrides derived from [OpenCLI](https://github.com/jackwener/OpenCLI), Apache-2.0. They are fixtures rather than installed site commands. The full license is in `tools/fixtures/search-import-source/LICENSE`.

The application workflow is a new implementation. No third-party form actuator or per-site filler is installed by the plugin. Runtime package licenses ship with their installed distributions; Python dependencies and the npm lockfile declare those packages.
