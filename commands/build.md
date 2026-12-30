---
description: Build every worksite page a Gantry installation config names, and the index that links them
argument-hint: "<installation config>"
allowed-tools: Bash(bash "${CLAUDE_PLUGIN_ROOT}/tools/gantry-build.sh"), Bash(bash "${CLAUDE_PLUGIN_ROOT}/tools/gantry-build.sh" *)
---

# /gantry:build

**Usage:** `/gantry:build <installation config>`

Loads the installation config, checks it, and builds every site that
devagent's config names: each site's worksite page under
`<output_dir>/sites/`, then the daily page, `<output_dir>/daily.html`, then the
week view, `<output_dir>/week.html`, then,
when the config names a lane plan, the lane board, `<output_dir>/lanes.html`,
then, when the config has a `[look_back]` table, a look-back page for each of
the last weeks, `<output_dir>/look-back-week-<start>.html`, then
the strategic page, `<output_dir>/strategic.html`, then the requirements
traceability matrix, `<output_dir>/rtm.html` with its spreadsheet copy
`<output_dir>/rtm.csv`, then
`<output_dir>/index.html`, which links them, then the week plan,
`<output_dir>/week-plan.json`. Every page starts with a navigation bar that
links the views and the installation's own links (its `[[link]]` tables). It
prints one absolute path per file written, then one `trace <site>:` line
per written page whose site is in the trace, whose trace report has an
item or that has verification evidence, then one
`fires: N; sources not fully read: M` line. A site that
cannot be built is
listed on the index and on stderr with its reason, and does not stop the
others. Building one site's page alone is `gantry build --site`, which this
command does not pass.

The argument the user gave, verbatim, is between the two marker lines:

-----BEGIN ARGUMENT-----
$ARGUMENTS
-----END ARGUMENT-----

## Run the launcher

<!-- Editor note: the launcher's grammar (gantry-build.sh [<config>]) is in
tools/gantry-build.sh, and docs/config.md documents it. -->

Make exactly one Bash tool call:

```bash
bash "${CLAUDE_PLUGIN_ROOT}/tools/gantry-build.sh" '<ARG>'
```

`<ARG>` is the argument above, verbatim, as ONE single-quoted word: write
each `'` inside it as `'\''`, and change nothing else.

- Never pass the argument unquoted or inside double quotes: the shell must
  not expand anything in it.
- If the argument is empty, run the launcher with no argument:
  `bash "${CLAUDE_PLUGIN_ROOT}/tools/gantry-build.sh"`. Gantry then reports
  the missing `--config` itself.
- Do not `cd` first, so a relative path resolves against this session's
  working directory.
- Do not chain other commands before or after it.

Relay the output (stdout and stderr) and the exit status to the user
unchanged: exit 0 is success, the daily page, the week view, the lane board when
there is a lane plan, the strategic page, the index and at least one site page were written (sites not built and
warnings do not change it); 1 is a config error, devagent's portfolio JSON is missing or
cannot be read (run `/devagent:portfolio`, then build again), no site page was written, the index or the
output folder cannot be written, daily.html cannot be made or written, the week page cannot be rendered or
written, lanes.html cannot be made or written, live-data.json cannot be
written or removed, a look-back page cannot be
rendered or written or the look-back weeks cannot be worked out, the plan
file cannot be written, or strategic.html cannot be
made or written;
2 is a usage error. A matrix that cannot be made or written prints
`gantry: warning: RTM not built: <reason>` and leaves the exit code alone.
