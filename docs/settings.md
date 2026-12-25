# Settings

Set these in the client's server entry (`claude mcp add ... -e NAME=value`, or `env` in
Codex), and for NX where noted.

| Variable | Use |
| --- | --- |
| `NX_MCP_WORKSPACE` | Another workspace folder. Set the same value for NX and the client |
| `NX_MCP_SURFACE` | `full` shows every NX tool to the client directly (more context, fewer steps); default `agent` |
| `NXONAUT_RULES_PROFILE` | Engineering standards Claude follows: `ISO` (default), `CH`, `DE` or `US`. `"profile"` in `<workspace>/nxonaut-rules.json` wins, and that file's own rules come on top |
| `NX_MCP_AUTOSAVE` | For NX: minutes between automatic saves of the parts NXonaut created itself (default `2`; `0` or `off`: never). Your own parts are never saved automatically. Undo goes back to the last autosave, not past it |
| `NX_MCP_DRAWING_REFRESH` | For NX: `each` updates a part's drawing views, parts lists and callouts after every model step again. By default they update at the next drawing call, batch, save or export (on a large assembly drawing the update took about a minute per step) |
| `NX_MCP_DRAWING_GRID` | For NX: where NXonaut places drawing views, dimensions and notes itself, it snaps them to NX's drawing grid when Snap to Grid is on (Preferences > Grid), like a manual placement. `off`: no snapping; a number (e.g. `5`): that step in mm instead of NX's grid. Positions Claude gives explicitly for dimensions and notes are kept as given |
| `NXONAUT_ERROR_REPORTS` | `on` or `off`: anonymous error reports (see [Error reports](error-reports.md)); off by default |
| `NXONAUT_ALLOW_SCRIPTS` | `0` turns off `nx_run_journal` (Claude's own NX Open scripts; on by default). Set it for the client and NX, or put `{"allow_scripts": false}` in `<workspace>/.nxonaut/config.json`, which both read |
| `NXONAUT_FREECAD` | `freecadcmd`, or the folder FreeCAD is installed in, for `nx_export_freecad`. Default: the newest FreeCAD found under Program Files or in the user's programs. Set it for NX |
| `NXONAUT_MAX_INSTANCES` | Most NX windows NXonaut works in and starts at once (default `4`; each needs an NX licence). Or `{"max_nx_instances": 4}` in `<workspace>/.nxonaut/config.json`. See [Several NX windows](working-in-nx.md#several-nx-windows-at-once) |
| `NXONAUT_NX_MEMORY_GB` | Free memory one more NX needs before `nx_instances` starts it (default `3.5`) |
| `NXONAUT_NX_LAUNCHER` | The program or `.bat` that starts NX, when `nx_instances` should start more NX another way than the running one was started (e.g. a company launcher) |
| `NXONAUT_UPDATE_REPO` | `<owner>/<repository>`: look there once a day for a newer release (one anonymous request to GitHub; the panel shows a line when there is one). Not set by default: nobody is asked |
| `NXONAUT_UPDATE_CHECK` | `off`: no such look even when a repository is set |
| `NXONAUT_REPORT_REPO` | `<owner>/<repository>` whose GitHub issues take error reports. Not set by default: reports stay on this computer |
| `NX_MCP_BRIDGE_DESCRIPTOR` | Only for a non-standard setup: the bridge file NX writes (for NX, `NX_MCP_UI_DESCRIPTOR` sets where it writes it) |
