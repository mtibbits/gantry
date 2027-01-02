# Page safety checkers

Gantry's pages put project text, written by people, into HTML. A title that
holds markup must show as text, never run as script, and a page must never
load anything from outside itself. Two static checkers in
`tests/page_safety.py`, and the page-script harness in
`tests/page_script/harness.py`, hold every view's tests to that:

- `page_findings` and `assert_page_safe` check a page against the **page
  rules** and the embedded-data contract;
- `assert_no_external_resources` checks that no listed URL attribute, style
  or meta can load a resource, and that the page's own CSP meta comes first
  in the head;
- the [page-script harness](#page-script-harness) runs the page's own script
  in jsdom and checks what it built, which no static read can see.

The two static checkers read the page text with one standard-library
`html.parser` pass. All three are test helpers, not part of the installed
package: a view's tests import the checkers as `page_safety`, the way they
import `helpers_config`, and the harness as `page_script.harness`.

## The page rules

A page breaks the rules when it holds:

1. a tag not in `allowed_tags`;
2. an attribute not in `allowed_attrs` (every one is reported, including one
   on a tag that is itself not allowed), or a `rel` or `target` on any
   element but an `a`;
3. a comment, in any of its forms;
4. a `script` whose `id` is not in `own_script_ids` (a script with no id
   breaks this rule too).

`HOSTILE` is the list of strings a view's tests plant in its records. Each
one targets a context a value can escape from:

| Entry | Why it is there |
|---|---|
| a script element | the plainest injection in element context |
| a script end tag, then a script | breaks out of a script block that embeds the value raw |
| an image with an error handler | an element with an event handler, no script tag needed |
| a quote, a closing bracket, then an svg with a load handler | breaks out of a double-quoted attribute |
| a single quote, then a mouse-over handler | breaks out of a single-quoted attribute |
| a comment opener | swallows the rest of a page that embeds it raw |
| the line and paragraph separators | legal in JSON, but they end a line in older script parsers |
| `__proto__` | an object key that a careless merge turns into a prototype change |
| `{{DATA}}` | a template placeholder that must stay text, never be filled twice |
| an already-escaped ampersand | catches double escaping and double unescaping |
| title, style and textarea end tags, then a script | breaks out of a raw-text element, such as the page title, that embeds the value raw |

## `page_rules.json`

The rules live in `tests/page_script/page_rules.json`, a JSON object with
exactly three keys, each a sorted list of lower-case names:

- `allowed_tags`: element names;
- `allowed_attrs`: attribute names (`rel` and `target` are listed, and both
  checkers still refuse them on anything but an `a` whose `href` is written as
  an [outside address](#outside-links): `OUTSIDE_ONLY` in
  `tests/page_safety.py`);
- `own_script_ids`: the ids of the page's own script blocks, the embedded
  data among them.

`check_rules` is the one check behind the file, the `rules=` argument and
the [page-script harness](#page-script-harness). It returns each list as a
frozenset, and it raises `ValueError` naming the defect when the value is
not an object, the keys are
not exactly those three, a value is not a list, an item is not a non-empty
lower-case string, an item is listed twice, or an `allowed_attrs` item is an
event handler (it starts with `on`). `RULES` is the parsed file, and it is
checked when the module is imported, so a bad file stops every test that
imports `page_safety`.

Both page checkers take `rules=`. When it is left out they check `RULES` at
call time, so a test can swap the module's `RULES` and see the change.

A view that needs a new tag, attribute or script id adds it to the file in
its own change, with the tests that show it rendering safely. An `on*`
attribute is never added: `check_rules` refuses one. The file lives under
`tests/page_script/` because it describes test pages, not the package.

## `page_findings` and `assert_page_safe`

`page_findings(page, rules=None)` returns a list of `Finding` tuples in
document order. Names are lower-case.

| `rule` | `tag` | `attr` | `line` |
|---|---|---|---|
| `tag` | the tag | `None` | the tag's line |
| `attribute` | the tag | the attribute | the tag's line |
| `comment` | `None` | `None` | where the comment starts |
| `script` | `script` | its id, or `None` when it has none | the tag's line |

A comment is anything `html.parser` reports as a comment, a processing
instruction or a declaration other than the doctype: the ordinary form, a
question-mark form, a CDATA section and a conditional comment each give one
finding, on every Python version CI runs.

Inside an `svg` or `math`, no element's text is read raw: the children of
`title`, `style` and `script` are read as markup, the way a browser reads
them there, so a raw value in an SVG tooltip is found, and so is one in an
own-id script nested in an `svg`.

`assert_page_safe(page, planted, rules=None)` lists every finding, then
checks the embedded data:

- the page holds exactly one `<script type="application/json"
  id="gantry-data">` (both attributes exact);
- no other `script` carries `id="gantry-data"`: the id is an own script id,
  so the page rules alone would let one run;
- its text is JSON (`NaN` and `Infinity` are refused);
- every planted value is in the data, as a string value or an object key, at
  any depth.

It raises one `AssertionError` listing every problem, each with its line
where it has one (a missing, doubled or non-JSON data block has none), or
returns the parsed data. `planted` is a collection of strings; a bare string
is refused with `TypeError`.

## `assert_no_external_resources`

`assert_no_external_resources(page, links=(), page_name=None, machine_links=())`
raises one `AssertionError` listing every problem, or returns `None`. `links`
and `machine_links` are for the installation's own addresses
([Outside links](#outside-links)). `page_name`
is the page's path under the output folder, which decides the policy it must
carry ([The two pages that may ask](#the-two-pages-that-may-ask)).

**URL attributes.** On any element, each of `src`, `href`, `xlink:href`,
`srcset`, `action`, `formaction`, `poster` and `data` must be empty or a
`#fragment`, after stripping control characters and spaces from both ends.
A valueless attribute counts as empty. Each candidate in `srcset` is judged
by its first token. An `href` on an `a` may also be a relative link: no
scheme, no leading slash or backslash, no query, and no space or control
character inside. The page rules allow `a` and `href` for exactly that: the
index links each site page, a view links a leaf's anchor, every page's
navigation bar links the views, and a sample page's stamp links the folder
above the output folder, only by relative links. The one exception is an
[outside link](#outside-links).

| Passes | Fails |
|---|---|
| `#leaf`, `#leaf%2D1`, an empty value | `https:` or `http:` anywhere |
| `other.html#leaf-1` on an `a` | a protocol-relative or `file:` URL |
| `sites/other.html#leaf-1` on an `a` | `data:`, `blob:` or `javascript:` |
| `../index.html` on an `a` | a root-relative link such as `/x.html` |
| an address in `links`, on an `a` in the bar | that address anywhere else |
| a machine's address in `machine_links`, on an `a` beside that machine's health | that address anywhere else |
| | a link with a query, or a backslash |
| | a relative `src`, such as `a.png` |

### Outside links

An installation may list links of its own for the navigation bar
([the `[[link]]` tables](config.md), #293). The checker accepts such a link
only when its caller passes the address in `links`, and only when all of
these hold:

- the `href`'s raw value, with nothing stripped, is one of `links`;
- `target` is exactly `_blank`, and `rel`, split at ASCII whitespace, holds
  both `noopener` and `noreferrer`, so the page's address is not sent on;
- the `a` stands directly in the bar: the `nav` that opens the body, with
  only ASCII whitespace before it, back to the head's end, and with no
  content written in the head, where a browser would open the body early. A
  second `nav`, an element inside the bar and the rest of the page are not
  the bar. For this rule every start tag opens an element, so a link after an
  unclosed one is refused.

A machine may have a link of its own, which the lane board shows beside the
machine's health (#289). Its caller passes `machine_links`, with one item for
each machine in the config's order: an address, or `None` for a machine without
one. The link is written as one in the bar is, and only its place differs:

- it stands directly in a `span` with the class `health`. Before it, that
  `span` holds one `b`, whose text is not blank and which holds no element,
  and otherwise only ASCII whitespace;
- the `span` stands directly in an `li` with the id `machine-<n>`, where `n`
  counts the machines from 0;
- the `href` is item `n` of `machine_links`: that machine's own address.

`links` does not cover this place, and `machine_links` does not cover the bar.

With neither, which is the default, every absolute link fails. An
address must also look like one: `check_links` raises `TypeError` for one
string or an item that is not a string, and `ValueError` for a string that
`ADDRESS_PATTERN` does not match in full, so no test can hand a checker
`javascript:`. `check_machine_links` does the same, and takes `None` too. The pattern is the config's own, `ADDRESS_PATTERN` in
`gantry/links.py`; a test holds the two strings equal and runs one table of
addresses through Python and JavaScript.

### Other ways to load

**Meta, `@import` and `url()`.** A `meta` with an `http-equiv` other than
the CSP fails (a refresh, for one). `@import` fails in a `style` element or a
`style` attribute; a `style` element's text is judged whole, up to its end
tag, even when child tags inside an `svg` split it, and a self-closing
`<style/>` opens one, as in a browser. `url()` fails in a
`style` element and in any attribute value unless its argument is a
fragment, as in `url(#arrow)`.

**The head.** The page needs one `<meta charset="utf-8">`, directly followed
(only ASCII whitespace between) by the page's CSP meta. Any other character,
a no-break space among them, opens the body in a browser. When the page has a
`head` tag, the charset meta opens it. With or without one, no element other
than `html` and `head`, no comment and no text comes before the charset meta,
so a browser cannot meet a body element before the CSP. The CSP meta is
`CSP_META`, verbatim:

```html
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
```

#### The two pages that may ask

Two pages differ: `daily.html` outside sample mode (#330), and `lanes.html` as
`gantry serve` sends it when the live lane board is on (#290). A script on each
asks the page's own address with a `HEAD` request before it reloads the page,
and a browser sends that request only when the policy allows it. So their
policy is `CONNECT_CSP_CONTENT`, which adds one source and nothing else:

```html
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; connect-src 'self'">
```

`CONNECT_SCRIPTS` names each page and its script. The checker asks for this
policy, exactly, when `page_name` is `daily.html` and the page holds the script
`gantry-page`, or is `lanes.html` and it holds `gantry-live`. It asks every
other page for `CSP_META`: the sample's `daily.html`, which has no script, the
`lanes.html` that a build writes, which has only `gantry-page`, a site's page
such as `sites/daily.html`, and any page checked with no `page_name`. No
other `connect-src` source is taken on any page, and one of the two that has
its script and not this policy fails too, because it could never reload.

The CSP guards a browser only. It allows inline script, because a page's
own script is inline, so escaping is still the defence; under a test, this
checker is the guard.

## How a view's tests use them

1. Build the page from records that hold every `HOSTILE` string.
2. `data = assert_page_safe(text, planted)`: the page breaks no rule, and the
   planted values reached the data.
3. `assert_no_external_resources(text)`, with `links=` only for a page of an
   installation that lists links of its own, `machine_links=` only for a lane
   board whose machines have links, and `page_name=` for the
   daily page and a lane board that was served live.
4. Assert on `data`, which is what the page's own script will read.

The two committed pages in `tests/page_script/known_bad/` show each checker
failing on a value written raw, in element and in attribute context. Every
other test page is built by the test at run time and never committed: the
commit check refuses an HTML file anywhere else.

## Page-script harness

The harness loads a page into [jsdom](https://github.com/jsdom/jsdom), runs
its own scripts, and lets a test drive it and look at what it built. It is
`tests/page_script/harness.py`, which starts a Node.js child running
`tests/page_script/driver.js` and talks to it in JSON lines. A test opens a
page with `open_page` (or a served one with `open_url`), works it with
`drive`, reads it with `query`, and checks what its script built with
`planted_nodes`.

- `open_page(path, clock=None, record_scrolls=False)` is a context manager: it loads the page,
  waits for its load event and one settle step, and yields a page. The
  page's scripts run; nothing else it names is loaded. With `clock=`, a
  timezone-aware `datetime`, the page runs on a controlled clock (see
  [Clock, visibility and reload](#clock-visibility-and-reload)); a naive one,
  or anything else, is a `TypeError`. With `record_scrolls=True`, elements
  have a `scrollIntoView` that `page.scrolls()` reports on; a value that is
  not a bool is a `TypeError`. jsdom is no sandbox: a page's script
  runs with the test process's rights, so the harness is only for pages
  Gantry's own templates built, never for a page from outside the
  repository.
- `open_url(url, clock=None, record_scrolls=False)` opens a served page the same way, from an
  `http://` URL whose host is written as `127.0.0.1` or `[::1]`: never
  `localhost`, and with a port of at most 65535. Any other URL is a
  `HarnessError` before any request is made. The driver fetches the URL with
  one `GET`, through no proxy, within 10 seconds; a status outside 2xx (a 3xx
  is not followed) or no answer is a `HarnessError`, on open and on reload
  alike. The URL is the page's own URL. `open_url` runs whatever answers on
  the loopback port, with the test process's rights, so it is only for pages
  a test serves itself.
- `page.drive(control, value)` sets a control the way a user would (see
  [Control convention](#control-convention)), then settles.
- `page.leave(control, value)` moves focus off an item of a
  `data-control-items` container: it finds the item as `drive` does and
  fires a bubbling `focusout` with no `relatedTarget` on it, as a blur
  does, then settles. Any other kind of control is a `PageScriptError`.
- `page.chip(item, req, action="click")` clicks, or with `"focus"` focuses,
  the `[data-req]` element whose `data-req` is `req` inside the item whose
  `data-item` is `item`, in any `data-control-items` container; both are
  matched by comparing attributes. A missing chip, an action other than
  `click` or `focus`, or a chip that cannot take focus is a
  `PageScriptError`.
- `page.key(name)` fires a bubbling `keydown` with that `key` on the
  focused element, or on the body when nothing has focus, then settles.
- The event operations (#80) are `click`, `pointer`, `focus`, `blur`,
  `focus_event`, `key_at` and `active`. All but `active` take a *target*: a
  CSS selector, meaning its first match, or a `(selector, index)` tuple,
  meaning its index-th match from 0. A target with no match is a `PageScriptError`
  (`<op>: "<selector>" has no match at index <n>`). Each settles after its
  event, as `drive` does. Arguments are checked before anything is sent: a
  target of another type is a `TypeError`, and a negative index or an event
  or pointer type outside the lists below is a `ValueError`.
- `page.click(target)` fires a bubbling, cancelable `click` on the target.
  It reaches SVG elements, which jsdom gives no `click()`.
- `page.pointer(event, target, pointer_type="mouse", related=None)` fires
  one `pointerover` or `pointerout` on the target, with `pointerType`
  `mouse`, `pen` or `touch`, and with `relatedTarget` set to the `related`
  target, or to nothing.
- `page.focus(target)` and `page.blur(target)` call the element's own
  `focus()` and `blur()`, so the page sees the same `focusin` and
  `focusout` a script's call gives. A target that is not focused afterwards
  is a `PageScriptError` naming it (`cannot take focus`).
- `page.focus_event(event, target, related=None)` fires a bubbling
  `focusin` or `focusout` on the target, with `relatedTarget` set to the
  `related` target or to nothing, and moves no focus.
- `page.key_at(target, name)` fires a bubbling `keydown` with that `key` on
  the target, wherever the focus is, and moves no focus.
- `page.active()` returns the focused element, in `query`'s shape, or
  `None` when nothing or the body has focus.
- `page.scrolls()` returns each `scrollIntoView` call the page made, in
  order, on a page opened with `record_scrolls=True`: its `element`, in
  `query`'s shape and as it is now; `connected`, whether that element is
  still in the document; and `options`, the argument as it was at the call,
  or `None` when there was none. An argument JSON cannot carry is an error
  thrown into the page, which fails the step unless the page catches it. The
  list is kept across a reload, whose old elements are no longer connected.
- `page.query(selector)` returns the matching elements, in document order,
  each with its `tag`, `attrs`, `classes` and `text`. The `tag` is lower
  case; attribute names are as the live DOM holds them, so an SVG name keeps
  its case, such as `viewBox`.
- `page.remember(name, selector)` keeps, inside the driver and under `name`,
  the elements the selector matches now, in document order. It replaces any
  earlier set under that name and returns how many. A selector that matches
  nothing is a `PageScriptError` and leaves any earlier set in place.
  `page.same(name)` runs that selector again and is true only for the same
  nodes, as many, in the same order, so it tells a node a redraw kept from an
  equal one it rebuilt, which `query` cannot. The harness holds the
  references and writes nothing to the page. It compares elements only, so a
  kept element whose text was rewritten is still the same.
- `page.planted_nodes(planted, rules=None, links=(), machine_links=())`
  reports three lists:
  - `created`: each element or attribute a planted value built, because the
    page wrote it as markup. The harness parses each value inertly, as markup
    and inside a double-quoted, single-quoted and unquoted attribute, and
    looks for what that parse builds in the live document.
  - `violations`: each break of the page rules in the live document, in the
    same shapes as `page_findings` (`rule`, `tag`, `attr`). It has one rule
    more, `href`: an `href`, on any element, that
    `assert_no_external_resources` would refuse. `links` and
    `machine_links` work as they do there, so a link the page's own script built is held to the
    [outside link](#outside-links) rule too.
  - `unrendered`: each planted value that is in neither an attribute value
    nor any text outside `script`, `style` and `template`, and built nothing
    either: the page dropped it.

  `rules=` works as it does for the static checkers: `check_rules` checks it,
  and `RULES` is read at call time when it is left out. On each kind of
  break a page writes statically, and on both known-bad pages, the
  harness's `violations` and `page_findings` agree, and a test holds them
  equal; [Limits](#limits) lists the markup where they differ.
- `run_function(path, name, args=())` loads the page in a fresh window and
  calls the function at a dotted name, such as `gantryTest.pairs`, with
  `args` rebuilt as page values. The name resolves one own property at a
  time from `window`, so a top-level `const`, `let` or `class` is out of
  reach: a view assigns `globalThis.<name>`, or uses `function` or `var`.
  The return value comes back as JSON would carry it, with a `Map` as a list
  of `[key, value]` pairs in its order; `undefined`, a function, a `Set` or a
  non-finite number fails. A cyclic value, a plain object tagged `Map`, or a
  value that throws while it is read fails as a `PageScriptError`; a real
  `Map` is read through its own entries, whatever its iterator says.

Two errors keep the page's failures apart from the harness's own:

- `PageScriptError`: a script error at load, in a listener or in a timer's
  callback (a thrown value of any kind, or a promise the page leaves
  rejected), a use of something jsdom does not implement, a refused network
  call or timer, the timer limit or the reload limit, a request refused on a
  clock page (raised at the end of the step even when the page caught it), a
  refused navigation, a missing or disabled control or value, a `remember`
  selector that matches nothing, or a `run_function` name that is not
  defined, is not a function, throws, returns what JSON cannot carry, or
  returns a value that throws while it is read;
- `HarnessError`: Node or jsdom is not ready, `package.json` pins no jsdom,
  the installed jsdom's `package.json` is not an object with a string
  `version`, the driver could not start, exited or sent no reply within
  `REPLY_TIMEOUT` seconds, the reply broke the protocol or had the wrong
  shape, a selector is invalid, a `same`
  name nothing was remembered under, a time control on a page opened
  without a clock, `scrolls` on a page opened without `record_scrolls`, a
  URL `open_url` refuses, or a served page that answers
  outside 2xx or not at all (on a reload this also closes the page). A new
  driver waits `max(START_TIMEOUT, REPLY_TIMEOUT)` seconds for jsdom to
  load, so a short `REPLY_TIMEOUT` still times the page, not the load, and
  raising `REPLY_TIMEOUT` alone on a slow host stretches the load too.

The harness loads no subresource: a `script src`, a stylesheet or a frame
the page names is never fetched, and `fetch`, `XMLHttpRequest`, `WebSocket`
and `EventSource` throw. The one exception is a clock page's own `HEAD`,
answered from `set_status`. jsdom does not enforce the CSP, so
`assert_no_external_resources` stays the guard against a page that would
load one in a browser.

### Clock, visibility and reload

**Off unless asked.** A page opened without `clock=` behaves as above: every
timer and every request throws, `document.hidden` is `false`, and
`location.reload()` is a `PageScriptError`. On such a page `advance`,
`set_clock`, `set_status`, `requests` and `reloads` are a `HarnessError`;
`set_visible` works on any page.

**The controlled clock.** With `clock=`, before the page's script runs,
`Date.now()`, `new Date()` and `Date()` read the controlled clock, and
`performance.now()` starts at 0. `setTimeout`, `setInterval`,
`clearTimeout` and `clearInterval` work on it. A timer never runs on its
own, so each step still ends at an exact settle point. `requestAnimationFrame`
still throws, and so does a timer whose handler is not a function.

- `page.advance(seconds)` moves the clock forward, in whole milliseconds,
  and runs every timer due in that span: earliest first, ties in the order
  they were set, each with the clock at its due time (or now, if that is
  later), with a settle after each. A timer set during the span that falls
  due within it runs too; an interval runs next one period after its last
  run. The clock ends at the span's end. A timer's error is a
  `PageScriptError` that stops the advance with the clock at that run, and
  more than 10,000 timer runs in one `advance` is a `PageScriptError`
  ("timer limit"), so a zero-delay loop fails rather than hangs. `seconds`
  is a finite number, not negative.
- `page.set_clock(instant)` sets the clock `Date` reads, forward or back, as
  a device's clock can change. It runs no timer and moves neither
  `performance.now()` nor any timer's due time.

**One time zone.** The driver always runs with `TZ=UTC`, with or without a
clock, so `new Date().toString()` reads `GMT+0000` on every machine. That
fixes the zone, not the text: the locale is still the machine's (see
[Limits](#limits)).

**Visibility.** `page.set_visible(visible)`, `True` or `False`, sets
`document.hidden` and `document.visibilityState` (`"visible"` or
`"hidden"`). When the value changes it fires `visibilitychange` on
`document` and settles; the same value fires nothing. While the page is
hidden, `advance` moves the clock and runs no timer: every timer that falls
due is held. `set_visible(True)` runs none of them, so a read right after it
sees only what the page's `visibilitychange` listener did. Held timers run
at the next `advance` (`advance(0)` included), before any other, in due
order, with the clock at the time they run. A held interval runs once,
however many periods it missed, and next one period after that.

**The page's own `HEAD`.** On a clock page, a `fetch` of the page's own URL
with method `HEAD`, in any case, is answered by the harness and sent
nowhere. The own URL is the URL the page was opened from, without its
fragment: fixed at open, kept across reloads, and unchanged by
`history.pushState`. A request's URL is resolved against `location.href`
and its fragment dropped before the comparison; a query makes it another
URL.

- `page.set_status(code)`, an integer from 200 to 599, makes the request
  resolve to a response with `status` (the code), `ok` (true for 2xx) and
  `statusText` (`""`), and nothing else. A 3xx is answered, not followed.
  Any other code is a `ValueError`.
- `page.set_status(None)`, the default, makes it reject with the page's own
  `TypeError`, as a request with no answer does in a browser.

The answer settles within the step that made the request. Every other
request (another method, another URL, `XMLHttpRequest`, `WebSocket`,
`EventSource`) is refused: the call throws into the page, and the step ends
in a `PageScriptError` naming it even when the page catches the error.
`page.requests()` lists every request the page made, refused ones included,
in order and across reloads. Each is a `Request` with four fields:
`method`, `url`, `cache` and `api` (`fetch`, `XMLHttpRequest`, `WebSocket`
or `EventSource`), with `None` for what the call never stated, such as the
method of a `new XMLHttpRequest()`.

**Reload.** On a clock page, `location.reload()` and `history.go(0)` both
count as a reload, carried out at the end of the step: the harness loads the
page again from where it was opened (the file read again, or the URL
fetched again), at the current time, with the clock, visibility, status and
request log kept and the old page's timers dropped. `page.reloads()` gives
the count; two calls in one step count 2 and load once. A reload during
`advance` lets the new page's timers run in the rest of the span. `query`,
`planted_nodes` and every other call act on the current page; a name
`remember` kept before a reload reads false in `same` after it.

As in a browser, the history entry keeps its state: `history.state` is there
again before the page's first script runs, and a page opened new has `null`.
The harness carries it as JSON, so a state that JSON does not hold, such as a
`Map`, a `Date` or a cycle, fails the step and the page is not loaded again.

- A step that fails drops its pending reload; the count stands. A browser
  would reload anyway.
- Work the reloading step queued, for example a `postMessage`, runs on the
  old page, within that step, before the reload.
- Every other navigation to a document is a `PageScriptError` at the end of
  the step: setting `location.href`, `location.assign`, `location.replace`
  or a followed link, including to the page's own URL, which jsdom would
  otherwise drop without a word. Only a change of fragment alone passes,
  such as setting `location.hash`: the URL equal apart from its fragment,
  and the new fragment present and different. Dropping the fragment, or
  navigating to the same one, is refused.

Without a clock, `location.reload()` stays a `PageScriptError`.

**Served pages.** A page opened by `open_url` with `clock=` is a clock page
whose reload fetches its URL again. Its own `HEAD` is still answered by
`set_status`, never by the server, and it still loads no subresource.

## Control convention

A view's interactive controls carry `data-control`, with one of three kinds:

- a `select[data-control]`: `drive` picks the option with the value, then
  fires a bubbling `change`;
- a `button[data-control][data-value]`, one per value: `drive` clicks the
  one whose `data-value` is the value;
- a `data-control-items` container whose items carry `data-item`: `drive`
  fires a bubbling `focusin` on the first item whose `data-item` is the
  value.

One exception: a worksite page's requirement chip (`g.chip[data-req]`, a
`role="button"` inside a network item) carries no `data-control`, because
its `data-req` repeats across items. `page.chip(item, req, action)` reaches
it by the item and the requirement together.

A `button[data-control]` with no `data-value`, such as the worksite page's
`Unpin` (`data-control="unpin"`), is none of the three kinds: `drive`
refuses it, and `page.click` presses it.

```html
<select data-control="lanes"><option value="1">1</option><option value="2">2</option></select>
<button data-control="zoom" data-value="wave">wave</button>
<button data-control="zoom" data-value="all">all</button>
<svg data-control="detail" data-control-items><g data-item="leaf-1"></g></svg>
```

The page listens with delegated listeners on `document`, never inline
handlers, which the page rules refuse. A control name with no match, with
matches of more than one kind, or of none of these kinds, a value it does
not offer, and a disabled `select`, option or button are each a
`PageScriptError`. A name shared by two `select`s, or by two buttons with
the same `data-value`, is ambiguous too: `drive` never picks one of them,
and raises `PageScriptError` with `control "<name>" is ambiguous`.

## Node.js

Node.js 24 is the supported development version, at Node.js 24.15.0 or
later, which jsdom 30.1.3 needs. Installed Gantry never needs Node.js; only
these tests do. `tests/page_script/package.json` pins jsdom exactly and its
lock is committed, so every machine installs the same tree:

```
npm ci --prefix tests/page_script
```

`node_modules` is never committed; every fresh checkout or worktree runs
`npm ci --prefix tests/page_script` again. In a run of
`tools/runner_suite.sh` it is a link to modules installed beforehand
([runner-suite.md](runner-suite.md)). Before Node.js 24 reaches its end
of life, the major moves to the next LTS line, with the jsdom pin and the
lock, in a change of its own. A bump regenerates the lock and runs the
commit check on it again; a hit inside an integrity hash takes an
exemption line, re-keyed at each bump. The driver wraps `navigate` in
`jsdom/lib/jsdom/living/window/navigation.js` before the first
`require("jsdom")`, because `Location-impl.js` destructures `navigate` at
load. A bump re-checks that the path still resolves (jsdom ships no
`exports` map), that `Location` and followed links still call that
`navigate`, and that it still takes `(window, newURL, flags)`.

## Gate

Each Node test asks for the `node` fixture, which calls `require_node`. It
finds one of four states:

| State | Locally | Under `CI` |
|---|---|---|
| no `node` on `PATH` | skips | fails |
| jsdom not installed | skips | fails |
| jsdom installed at another version than the pin | skips | fails |
| ready | runs | runs |

A `package.json` that cannot be read or pins no jsdom is a `HarnessError`,
not a skip, and so is an installed jsdom whose `package.json` is not an
object with a string `version`.

The reasons, verbatim (the CI failure adds a note that `CI` is set):

```
node is not on PATH
jsdom is not installed: run npm ci --prefix tests/page_script
jsdom <found> is installed, but package.json pins <pinned>: run npm ci --prefix tests/page_script
```

`CI` counts as set when it is not empty. GitHub sets it, and the test
workflow installs Node.js 24 and runs `npm ci --prefix tests/page_script` on
every leg, so a CI run can never pass on skipped Node tests. Tests run the
page-checker module and `tests/test_page_harness_time.py` with an empty
`PATH` to show both behaviours end to end. Each such child run is bounded by
`GATE_TIMEOUT` (600 seconds) in `tests/helpers_gate.py`, and a child that
times out or writes no junit file fails the test with its exit code and the
end of its stdout and stderr.

## How a view's tests use the harness

1. Ask for the `node` fixture, which calls `require_node`.
2. Write the page built from `HOSTILE` records, then `with open_page(path)
   as page:`.
3. `page.drive(...)` through the controls the view offers.
4. `page.query(...)` to assert on what the page shows.
5. `page.planted_nodes(HOSTILE)`: `created`, `violations` and `unrendered`
   are all empty; `links=` and `machine_links=` as for the static checker.
6. `run_function(path, ...)` for a pure function the page's script exposes.

For a page that checks itself on a timer:

1. Open it with `clock=`, or with `open_url(url, clock=...)` when a reload
   must fetch it again.
2. `page.set_status(...)` for the answer its own `HEAD` gets.
3. `page.advance(...)` and `page.set_visible(...)` to move time and to hide
   and show it.
4. `page.query(...)`, `page.requests()` and `page.reloads()` to assert on
   what it did.
5. Keep a negative control: a page that gets it wrong, such as one with no
   `visibilitychange` listener or one that reloads on any answer, fails the
   same test.

The committed page `tests/page_script/known_bad/raw_sink.html` writes a
`HOSTILE` value through `innerHTML`: both static checkers pass it, and the
harness reports the `img` and its handler it built.

## Limits

- The two checkers can differ on where an outside link stands. The static
  checker reads the tags as written, and the harness reads the tree a
  browser's parser builds from them. So the static checker refuses, and the
  harness accepts, a link in the bar after an unclosed `a`, after a void
  element such as `br`, inside a `table`, from which the parser moves it out,
  or in a bar with a comment before it.
- A script sink such as `innerHTML` is invisible to a static read: a page
  whose own script writes markup passes. The
  [page-script harness](#page-script-harness) covers it.
- The harness runs no timer unless the page is opened with a clock:
  without one, `setTimeout`, `setInterval` and `requestAnimationFrame`
  throw, so a page that needs one fails closed with a `PageScriptError`;
  with one, `requestAnimationFrame` still throws. Promises still settle
  before each reply.
- A clock replaces `Date`, `performance.now()` and the timers only. Other
  reads still see the real clock, among them (not an exhaustive list) `Intl`
  formatting with no date, `Event.timeStamp`, `performance.timeOrigin` and
  `document.lastModified`.
- Text formatted with no locale argument, such as `toLocaleTimeString()`,
  follows the machine's locale, so it differs between machines even under
  `TZ=UTC`. A page or test that needs stable text passes a locale.
- A hidden page's timers are all held, not throttled to a browser's
  schedule.
- A 3xx status is answered as is, not followed. The answered response has
  three fields only: `status`, `ok` and `statusText`. The harness does not see
  a request's `redirect` option, so a page's test reads the options itself.
- More than 100 reloads carried out in one step fail it.
- On a clock page, navigating to the fragment the URL already has, such as
  following `<a href="#r1">` a second time, fails the step; a browser
  treats it as a fragment navigation.
- A reload starts a new window: `performance.now()` is 0 again, and nothing
  the old window held survives but what the harness keeps.
- On a page opened from a file, `localStorage` and `sessionStorage` throw,
  so a page that touches them is a `PageScriptError`. `ResizeObserver`,
  `IntersectionObserver` and a canvas `getContext` are missing or not
  implemented in jsdom, and fail the same way.
- jsdom does no layout: sizes and positions are zero. It has no
  `scrollIntoView` either, so an unguarded call fails the step; under
  `record_scrolls` the call is recorded and nothing moves. Where a page ends
  up is a check for a browser.
- A page's console output is discarded.
- jsdom does not enforce the CSP.
- `drive` fires only `change`, `click` and `focusin`; `leave` fires only
  `focusout`, `chip` only `click` or a focus, and `key` only `keydown`: no
  pointer movement, `keyup` or default action follows.
- `click` fires only `click`: no `mousedown`, `mouseup` or focus move.
  `pointer` fires only its one event: no `pointerenter`, `pointerleave` or
  `pointermove`, and no compatibility mouse events. `focus_event` and
  `key_at` move no focus. A page that tells a mouse from a keyboard by those
  other events is not exercised.
- A page that ignores a `focusin` repeating the last one, as the worksite
  page does to read focus coming back to the window, ignores a second
  `drive` of the same item control with no other `focusin` between: the
  second drive changes nothing.
- `same` compares elements, not their text nodes: a redraw that keeps an
  element but re-sets its text is not seen.
- The harness's `violations` and `page_findings` differ in detail on some
  statically written markup, though both fail the page: an element inside a
  `template` is reported only by `page_findings`, since the live document
  keeps template content apart; a valueless `<script id>` has the id `""`
  live and `None` statically; and `<image>` is `img` live.
- CSS escapes (a backslash escape inside `url` or `@import`) and strings in
  `image-set()` are not seen.
- Only the URL attributes listed above are checked. Others (`srcdoc`,
  `background`, `ping`, an svg `set`) are not seen; the page rules keep
  them out, so adding one to `allowed_attrs` needs a URL rule with it.
- A self-closing own-id `<script id="gantry-page"/>` passes, though a
  browser runs the text after it as that script. Only a template can
  write one; a record value cannot.
- Which element holds an own id is not checked: an element other than a
  script may carry `id="gantry-data"`, and `getElementById` would then
  find it before the data block.
- `title` and `textarea` text is raw text on newer Python versions and
  markup on 3.11, so a value written raw inside a `title` can give
  different findings on different CI versions.
- A record value holding `url(` in an attribute fails the check, even when
  it is only text: the check fails closed.
- `html.parser` is not an HTML5 parser, and its handling of malformed markup
  varies between Python versions. CI runs the oldest and newest supported
  versions.
