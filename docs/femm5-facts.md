# FEMM 5: preliminary facts for an agent driver

Status: preliminary analysis, written while building `data/commands.json`. Date of the underlying
checks: build `FEMM headless engine v5.0 06Oct2026`.

Build label: every measurement in this file was made on the install that reports itself as
`FEMM headless engine v5.0 06Oct2026` (`femm_headless.exe --version`; the executables carry the
link time 2026-10-07 00:54 UTC and no other build number). Notes for 0.2.0 to 0.3.0 called it
"build 20261101 (1144)"; that label has no source in the install or in the repository (it first
appears in the 0.2.0 commit without one), so 0.3.0 replaced it with 06Oct2026.

Evidence tags used below:

- **[manual]** stated in the FEMM 5.0 User's Manual (October 1, 2026), cited by heading.
- **[source]** read from the femm-qt source tree (`ipc/tcp_server.cpp`, `libfemm/*.cpp`, `readme.txt`,
  `docs/*.md`); a source reading, not a behavioural guarantee of every build.
- **[live]** observed by talking to `femm_headless.exe` v5.0 06Oct2026 over TCP on a spare port.
- **unverified** could not be checked from the available material.

## 1. What FEMM 5 is

- Three programs plus solvers. [manual] *Chapter 1 Introduction*: `femm_gui` (MDI pre/post-processor),
  `femm_headless` (same engine without a GUI; Python REPL when run from a terminal), and the solvers
  `fkn` (magnetics), `belasolv` (electrostatics), `hsolv` (heat flow), `csolv` (current flow). The `tangle`
  mesher is built into each solver.
- On Windows a second copy, `femm_headlessw.exe`, is linked as a GUI-subsystem app so no console window
  opens; the language bindings launch that copy. Linux and macOS build only `femm_headless`.
  [manual] *Chapter 1 Introduction*. [live] all three executables are present in the install `bin` folder
  (`femm_gui.exe`, `femm_headless.exe`, `femm_headlessw.exe`) together with `femm-lua.bat`.
- Problems handled: linear/nonlinear magnetostatic, linear/nonlinear time-harmonic magnetic, linear
  electrostatic, steady-state and transient heat flow, current flow; 2-D planar and axisymmetric.
  [manual] *Chapter 1 Introduction*.
- Four physics map to command prefixes: `mi_`/`mo_` magnetics, `ei_`/`eo_` electrostatics, `hi_`/`ho_`
  heat flow, `ci_`/`co_` current flow (i = pre-processor, o = post-processor). Document types for
  `newdocument(n)`: 0 magnetics, 1 electrostatics, 2 heat flow, 3 current flow. [manual] *3.5 Common
  Scripting Command Set*.

## 2. Command-line options

[manual] *1.1 Running FEMM from the Command Line*:

```
femm_gui      [--port N] [file]
femm_gui      -run script.py [args...]
femm_headless [--port N] [script.py]          run script, then keep listening on the TCP port
femm_headless -run script.py [args...]        batch: run and exit
femm_headless -i [script.py]                  interactive REPL (script runs first)
femm_headless --version | --help
```

- Default port 48015. `-run` exit codes: 0 success, 1 script error, 130 interrupted with Ctrl+C (headless);
  an unrecognised option exits with code 2 and prints usage.
- Everything after the script name goes to the script as `sys.argv[1:]`, so FEMM switches such as `--port`
  must come BEFORE the script name.
- `femm_headless` with no arguments at a terminal enters the REPL; started with no terminal it serves TCP.
  [live] `--help` text agrees: "REPL if stdin is a terminal, else TCP server".
- [live] `femm_headless.exe --version` prints `FEMM headless engine v5.0 06Oct2026`; this works without
  starting the Python engine or opening a port.
- `femm-lua [-h] [-p PORT] [script.lua]` runs legacy Lua 4 scripts against the same TCP interface; Lua is
  compatibility only, new work should use Python. [manual] *1.1*.
- `FEMM_DIR` and the PATH search for the executables are conventions of the pyFEMM binding, not of FEMM
  itself. [source] `pyfemm/femm.py`.

## 3. TCP IPC protocol

[manual] *Chapter 6 TCP/IP Interface*; checked against `ipc/tcp_server.cpp` [source] and [live].

| property | value |
|---|---|
| transport | TCP, one connection, plain text |
| address | localhost only: bound to `INADDR_LOOPBACK` [source] |
| port | default 48015; `--port N` overrides |
| framing | one request = one `\n`-terminated line; reply = one `\n`-terminated line (`\r\n` tolerated on input), except a string value containing newlines, which arrives as several lines (see "Core reliability") |
| request content | any statement or expression accepted by FEMM's MicroPython interpreter, e.g. `mi_addnode(0,0)` or `x=5` |
| success reply | the value rendered as text; empty line if the command produced no value |
| failure reply | one line starting with `error:` followed by the message, no space after the colon |
| tuples / multiple results | items separated by TAB characters |
| clients | single-client: a second connection gets `error:femm-qt is already connected to another client` and is closed [source][live] |
| lifetime | the FEMM process exits when its client disconnects [manual][source][live: exit within 0.5 s of close]; `quit()` also exits. Not when the client vanishes during a solve or before any client connected: see "Core reliability" |
| receive buffer | 65536 bytes [source]. A longer line is not safe [live: a 70 000 character line was truncated and the tail was evaluated as a separate command] |
| TCP_NODELAY | set on the server socket; clients should set it too [source] |

Value rendering, [manual] *Chapter 6* plus [live]:

- Booleans are `true` / `false` (lower case). Strings are returned unquoted. `None` becomes an empty line.
  [live] `True` -> `true`, `"abc"` -> `abc`, `[1,2,3]` -> `[1, 2, 3]`.
- Real numbers are printed in shortest round-trip form (`0.1`, not `0.10000000000000001`); integers print
  without a decimal point. [source] `libfemm/py_state.cpp` (`append_g`).
- Complex numbers use the imaginary-unit spelling `I` (capital), never `j`: `1+I*2`, `I*2.5`, `I`, `-I`,
  `3+I`, `3-I*0.5`. [live] `complex(1,2)` -> `1+I*2`; `2.5*I` -> `I*2.5`. A complex value whose imaginary
  part is exactly 0 prints as a plain real. Magnetics and current-flow results are complex when the
  frequency is nonzero. [source]
- Statement output (`print`) and tracebacks go to FEMM's own console, not into the reply. [manual] *Chapter 6*.
- Reply value for non-numeric Python lists is truncated at about 256 bytes (a design note in
  `docs/bulk-getters-design.md`; [live] enumerating `globals()` as a list of strings was cut off
  mid-string). Return tab-joined strings or use the documented flat getters instead of printing big lists.
  [live, 5.0.20261101 build 1144] The text of any list or dict, numbers included, is cut at 255 bytes without a
  mark; a string is sent whole, so `repr(x)` returns all of it, and a tuple of numbers arrives tab-separated and whole.
- Backslashes in file names: a script string needs them doubled (the pyFEMM binding doubles every `\`
  before sending). Forward slashes are accepted on all platforms and results come back with forward
  slashes. [manual] *3.3 Files and Directories*, `mi_saveas` entry. See "Request line escaping" below
  for what the doubling does to quotes.
- Tab-separated replies of unknown length (bulk getters) are flat arrays; reshape on the client. [manual]
  *3.7.5 Miscellaneous*; [live] 4674 nodes -> 9348 tokens.

Parsing pitfall in pyFEMM: `FemmSession.callfemm` replaces every `I` and `i` in each token with `1j` before
`eval`, so a string result containing a letter `i` (for example a path or title from `mo_gettitle()`) comes
back mangled. A new client should parse tokens with a numeric/complex regex and otherwise return the raw
string. [source] `pyfemm/femm.py`.

### Request line escaping (measured live, FEMM 5.0 build 06Oct2026; 0.3.0)

The engine does **not** unescape a request line: it evaluates the line as ordinary MicroPython
source with the usual string-literal escapes. Exact bytes sent (no client-side doubling) and replies:

| line sent | reply | reading |
|---|---|---|
| `len("a\b")` | `2` | `\b` is the backspace escape |
| `len("a\\b")` | `3` | two backslashes = one literal backslash |
| `len("a\"b")` | `3` | `\"` escapes a quote ... |
| `len("a\\"b")` | `error:invalid syntax` | ... but `\\"` is a backslash, then the quote **ends** the literal |
| `len("a\nb")` / `len("a\x41b")` | `3` / `3` | escapes work; a real newline cannot be sent (it ends the request) |
| `"x#y)"` | `x#y)` | `#`, `)` are inert inside a literal |
| `len("é中")` | `2` | UTF-8 source, counted in characters |

pyFEMM and `FemmLink.raw` double every backslash of the line before sending, so a backslash typed in
a line always arrives as a literal backslash and **no escape sequence can be expressed**. Before
0.3.0 `ipc.encode_arg` escaped `"` as `\"`; after the doubling the wire carried `\\"` and the quote
closed the literal, so argument text ran as code (`mi_getmaterial('x",str(1/0))#')` answered
`error:divide by zero`; a material name `...",open('<file>','w').write('pwned'))#` passed to a
template created the file). Since 0.3.0 `ipc.encode_str` refuses `"` and control characters
(category Cc, line/paragraph separators, lone surrogates) with an input error and turns `\` into `/`;
the remaining text is the same literal with or without the doubling (journal replays and exported
pyFEMM scripts send it undoubled). Round trips through `str(...)`, `len(...)` and a material name
saved in a .fem file and read back return `it's`, `a#b)c`, `x),quit()#`, `é中 Ω` unchanged
(`tests/live/test_live_security.py`).

Error text examples [live]: `error:name 'mi_addnode' isn't defined` (no document yet, or typo),
`error:Couldn't load "NoSuchMat" from the materials library`, `error:File must be saved before analysis`,
`error:No area selected for integration`.

## 4. How the command set behaves

- Commands appear only when a document exists: `newdocument`, `open`/`opendocument`, `quit`,
  `setcurrentdirectory`, `getcurrentdirectory` and the console helpers are always defined; `mi_*` appears
  after a magnetics document is created or opened, `mo_*` after `mi_loadsolution()` (or opening a solution).
  [live] before `newdocument(0)` even `mi_addnode(0,0)` fails with a name error; after loading a solution
  all `mo_*` names exist. [source] `docs/pyfemm-inprocess-compat.md`.
- Enumeration over all four physics (opening an example, analysing and loading each) found 598 distinct
  `xx_` names, all present in `data/commands.json`. [live]
- Typical solve sequence: `newdocument(0)`, `mi_probdef(...)`, geometry, properties, `mi_saveas(path)`,
  `mi_analyze(1)`, `mi_loadsolution()`, then `mo_*`. The model must be saved before analysis. [manual]
  *3.6.4 Problem Commands*; [live] unsaved -> `File must be saved before analysis`. `mi_analyze` blocks until
  the solver finishes. `mi_createmesh()` is optional (analyze remeshes); the manual says it returns the element count
  [manual] *3.6.5 Mesh Commands*, but over IPC it returns nothing (see "Verified by the engineering build").
- Post-processing selections are stateful: `mo_selectblock(x,y)` TOGGLES, so selecting the same block twice
  deselects it and a following `mo_blockintegral` raises `No area selected for integration`. [live]
  Contours are built with `mo_addcontour`/`mo_bendcontour` and cleared with `mo_clearcontour`; the
  contour integral then reads them. [manual] *3.7.2 Selection Commands*.
- Multiple documents: `xi_setfocus("name")` / `xo_setfocus("name")` choose which open document later
  commands address; the solution extension may be omitted. [manual] *3.6.4*, *3.7.5*.
- Units: lengths in problem units (set in `xi_probdef`: "inches", "millimeters", "centimeters", "mils",
  "meters", "micrometers"), angles in degrees, frequency in Hz, current in A, conductivity of magnetic
  materials in MS/m, depth in problem units (the post-processor reports depth and length scale in metres).
  [manual] *3.6.4*, *3.6.9*; [live] `mi_getprobleminfo()` -> `0 0 10 0.001`, `mo_getprobleminfo()` ->
  `0 0 0.01 0.001` for depth 10 mm.
- Bulk getters return the whole mesh in one call and are far faster than per-item loops. Node and element
  indices are 1-based. [manual] *3.7.5 Miscellaneous* and the corresponding sections for the other
  physics; shapes are tabulated in `data/commands_summary.md`.
- Scripting uses MicroPython (an embedded Python 3). The script can define loops, functions and use
  `numpy`/`scipy` (provided by ulab), `math`, `cmath`, `os`, `json`, `re`, `csv`, `time` and more; `pandas`,
  `matplotlib`, `xlsxwriter`, `zipfile` are forwarded to a CPython installation if present. [manual]
  *3.1 What is Python Scripting?*, *3.2 Importing Python Modules*. `print` separates arguments with a TAB.
- `open("file")` with one argument naming a `.fem/.fee/.feh/.fec` is the FEMM document open (same as
  `opendocument`); any other call is Python's file `open`. [manual] *3.3 Files and Directories*.
- `smartmesh(state)` is a session-wide override (1 on, 0 off, -1 defer to the per-document
  `xi_smartmesh`). [manual] *3.5*.
- Predefined script names: `pi`, `uo`/`muo`, `eo`, unit multipliers (`mm`, `inch`, `cm`, `um`, `mil`, `Tesla`,
  `Gauss`, `Oersted`, ...), `AWG(n)` (mm). [manual] *3.4 Predefined Constants and Units*. Note `eo` is also a
  command prefix: the permittivity constant `eo` and the electrostatics post-processor prefix `eo_` do not
  collide, but it is a naming trap.

## 5. FEMM 5 versus FEMM 4.2

Items 1 to 6 come from the top-level `readme.txt` of the femm-qt tree [source] (author's release notes);
items 7 onward come from the manual and engine source.

1. Qt port of the Windows MDI program; builds on Windows, Linux, FreeBSD and macOS.
2. Meshing by `tangle`, compiled in as an internal library, instead of Triangle.
3. Solvers rebuilt around a whole-matrix incomplete-LDL^T preconditioner: stated as "2-3x faster than the
   previous block-SSOR scheme" and bit-deterministic run to run. The brief mentions 3-5x; **unverified**
   (no document in the checked material says 3-5x; the readme says 2-3x for the solvers). [source]
4. TCP IPC (localhost, newline-delimited) replaces the Windows-only ActiveX/COM server. [manual] *Chapter 6*.
5. MicroPython replaces Lua 4 as the embedded language; Lua 4 survives only as the `femm-lua` client for
   old scripts. [manual] *1.1*, *3.1*.
6. Bindings shipped: MATLAB/Octave, Python (pyFEMM), Mathematica, Scilab, Julia, Lua 4.
7. Bulk getters (`xo_getall...`, about 50x faster than per-item loops for nodes) and `xo_getnode`,
   `xo_getelement`, `xo_numnodes`, `xo_numelements`. [manual] *3.7.5* (and the same section in 3.9, 3.11,
   3.13). Whether `getnode`/`getelement` already existed in 4.2 is **unverified** here.
8. Periodic and anti-periodic air-gap boundaries (the sliding-band machinery used for rotating machines:
   `BdryFormat` 6 and 7 with inner/outer angles `ia`, `oa`, plus `mo_getgapb`, `mo_getgapa`,
   `mo_gapintegral`, `mo_getgapharmonics`, `mo_getallgap*`). [manual] *2.2.7 Definition of Properties*,
   *3.6.9*, *3.7.1*; `docs/eccentric-sliding-band.md` calls it "AGE" and cites Meeker 2018. Whether it is new
   relative to 4.2 is **unverified**: only that it is present in 5.0.
9. Command names carry exactly one underscore (`mi_addnode`); the longer 4.2-era spelling that broke names
   with more underscores is no longer accepted. [manual] *3.6 Magnetics Preprocessor Scripting Command Set*.
10. In-process pyFEMM compatibility: scripts written for pyFEMM run unchanged inside FEMM (`import femm`
    resolves to a proxy; `openfemm`/`closefemm` become no-ops), except 62 pyFEMM names that are Python-side
    conveniences and do not exist in the engine (listed in `data/commands_summary.md`). [source]
    `docs/pyfemm-inprocess-compat.md`. The compat note says "62"; counting its own tables literally gives
    23 + 36 + 3 helpers = 62 in the catalog. `*_getnodeindex`/`*_getelementindex` were invented in the port and
    removed on 2026-08-29.
11. Solution and input files are plain text (see section 7); results and plots can be written to CSV
    (`xo_makeplot(type, n, "file.csv")`); `xo_savemetafile` is a no-op, `xo_savebitmap` saves a bitmap
    screenshot of the current view. [manual] *3.7.5*, *3.6.10*.
12. Material library renames: the project notes (`CLAUDE.md`) record that many magnetic library names changed
    in FEMM 5 (for example `M-19 Steel` -> `M-19 14 mil`); the shipped libraries are `matlib.dat`,
    `statlib.dat`, `heatlib.dat`, `condlib.dat` and a user copy is kept under the personal FEMM directory.
    [manual] *Material Library* (2.2.7). Section 9 records the renames
    verified since; `mi_getmaterial("NoSuchName")` raises `Couldn't load "NoSuchName" from the materials library`
    [live].

## 6. Licensing

[source] `readme.txt` (femm-qt root) and `LICENSE-MIT`, `LICENSE-GPL`:

- MIT License: the femm-qt application (GUI, `libfemm` engine, IPC server, `tangle` mesher, shared math,
  language bindings) and the material libraries (`matlibs/README.md`).
- GNU GPL v3 or later: the finite-element solvers in `solvers/` (`fkn`, `belasolv`, `hsolv`, `csolv`).
  Alternative licences for the solvers are available from the author on request.
- Bundled third parties keep their own licences (Qt under LGPL-3.0, MicroPython, micropython-lib, ulab, the
  Boehm GC, Lua 4, LuaSocket, complexEigenPairSolver).
- Implication for this project: an MCP server that talks to FEMM over TCP and does not link the GPL solvers
  can be MIT. Redistributing FEMM binaries (or solver code) carries the GPL obligations for those parts.
  This is an engineering reading, not legal advice.

## 7. File formats

[manual] *2.2.9 Analysis Tasks* and the sibling sections for the other physics; the author's format
specifications (`docs/*-file-formats.pdf`, text versions of each `*-fmt` note) describe them in full:

| physics | input | output (solution) | solver |
|---|---|---|---|
| magnetics | `.fem` | `.ans` | `fkn` |
| electrostatics | `.fee` | `.res` | `belasolv` |
| heat flow | `.feh` | `.anh` | `hsolv` |
| current flow | `.fec` | `.anc` | `csolv` |

- Plain text, section headers in `[Tag]` form and property blocks in `<BeginBlock>`/`<EndBlock>`; floats are
  written with 17 significant digits; string comparison while parsing is case-insensitive. The solution
  file starts with a verbatim copy of the input file followed by a `[Solution]` section holding the mesh
  and field values. Element indices inside the file are 0-based, the scripting interface adds one.
  [format notes; manual *3.7.5*]
- `[LengthUnits]` in the file uses `microns`, while `xi_probdef` takes `"micrometers"`; `mils` appears in
  both (the engine also tolerates `"mills"`). [format notes; source]
- A solution can be reopened by `open("x.ans")` and `mi_setprevious("x.ans", 1|2)` uses a previous `.ans`
  for incremental or frozen permeability. [manual] *3.6.10 Miscellaneous*.
- DXF (revision 13 reading) can be imported and the geometry exported: `xi_readdxf`, `xi_savedxf`.
  [manual] *2.1 DXF Import/Export*.
- Material libraries `.dat` live beside the executables (read-only) and in the personal FEMM directory once
  edited (`%APPDATA%\FEMM\`, `~/Library/Application Support/FEMM/`, `~/.local/share/FEMM/`). [manual]
  *Material Library*.

## 8. Things an agent driver must remember

1. Every reply is exactly one line: check each for the `error:` prefix (a failed command leaves earlier edits in place).
2. Reply types are only text. Complex uses `I`; arrays are flat; strings are unquoted. Parse by command.
3. `mi_probdef` puts frequency first; `ci_probdef` third; `ei_`/`hi_` have none. `hi_addboundprop` takes
   `BdryFormat` second. `mi_addboundprop` has 12 positional parameters, `mi_addmaterial` 14.
4. Save before `*_analyze`; call `*_loadsolution` before any `xo_*`.
5. Always pass `editaction` to transform commands, and clear the selection between operations.
6. Block selection in the post-processor toggles. Clear it (`xo_clearblock`) before selecting.
7. One FEMM process serves one client; use one port per parallel session; the process dies with the socket.
8. Keep request lines well under 64 KiB; write long scripts to a file and `exec(open(path).read())` or use
   `femm_headless -run`.
9. Long calls (`analyze`, big meshes) block the reply; use per-call timeouts.

## 9. Unverified or open items

- *Settled (build 06Oct2026):* `ei_/hi_/ci_getprobleminfo` return three values `[type (0 planar),
  depth (problem units), length unit (m)]` - no frequency, not even for current flow
  (`ci_probdef(..., frequency=0, ..., depth=37)` gave `[0, 37, 0.001]`); `mi_getprobleminfo` returns
  four, `[type, frequency, depth, unit]` (`[0, 0, 37, 0.001]`). `data/commands.json` corrected.
- Meaning of the `acsolver` values 0/1 in `mi_probdef` beyond the file-format note (0 successive
  approximation, 1 Newton, from the `.fem` format table `[ACSolver]`).
- `propnum` index maps of the `*_modify*prop` commands: the manual tables are column-misaligned in the
  plain-text conversion; the maps in `commands.json` follow the argument order of the matching `add` command
  (exercised live: `mi_modifycircprop` index 1; `mi_modifymaterial` 1, 4, 5, 8 (below); the air-gap
  boundary's `mi_modifyboundprop` 10 and 11 (section "Air-gap element with the rotor outside")).
- *Settled (build 06Oct2026):* `mo_makeplot(0, 10, file, 0)` headless returns 10 (the number of
  points) and writes an 11-line CSV (header + 10 rows). Not documented in the manual.
- Typos in the manual's plain-text tables: `co_getpointvalues` calls `ox, oy` "permittivity"; the
  `*_makeplot` and `co_blockintegral` tables are shifted by one row in the extracted text (the order used in
  the catalog was confirmed for `co_blockintegral` against `docs/co_blockintegral_cases.csv`).
- Headless behaviour of GUI-only view commands (`xo_zoom`, `xo_showdensityplot`, `main_*`): registered, but
  their effect without a window was not tested.
- 3-5x speed-up claim is unverified (see section 5). The material renames are verified on build
  06Oct2026 for the cases the self-test exercises: `mi_getmaterial("M-19 Steel")` fails with
  `Couldn't load "M-19 Steel" from the materials library`, `M-19 14 mil` loads.

## Verified by the core-server build

All items below were observed live on `FEMM headless engine v5.0 06Oct2026` (Windows 11) while
building and testing the core tool groups (`tests/live/`). Tags as above: everything here is **[live]**.

**Scripting and processes**

- `exec(open("<abs path>.py").read())` works as one request: multi-line MicroPython runs inside the
  engine, sees all `mi_*`/`mo_*` commands as globals, and its variables persist for later requests.
  `open()` with one argument naming a `.py` file is Python's `open`; naming a FEMM document it opens
  the document. `print()` output of in-process code goes to the engine's stdout, not to the reply.
- A Python list or tuple *value* comes back as its repr in a single field (`"[6, 4958.0]"`), not
  tab-separated; the tools turn it back into data with `ast.literal_eval`.
- `femm_headless --port N -run script.py a b` runs the script with `sys.argv == [script, 'a', 'b']`
  and exits: code 0 on success, 1 on any script error (stderr: `Script error: <message>`). Without
  `--port` it still listens on 48015 while running, so pass a free port when sessions are open.
  `print(a, b)` separates with a tab.
- `femm-lua.bat -h -p PORT script.lua` (bin folder) runs an unchanged FEMM 4.2 Lua 4 script against a
  fresh headless engine, prints to stdout, returns exit code 0, and leaves no process behind.
  The .bat sets `FEMM_DIR` to its own folder and runs `lua4.exe -e "dofile([[<bin>\femm.lua]]);
  _femm_port=PORT; openfemm(1)" -f script.lua args...` (0 instead of 1 without `-h`); arguments end up
  in the script's `arg` table. Through `cmd /c femm-lua.bat`, an argument `& echo pwned > f` runs the
  second command (f is created); `femm_run_lua` therefore starts `lua4.exe` itself with that preamble
  (no shell; the same argument arrives as text in `arg[i]`, measured 2026-12-02 on build 06Oct2026).
- The bundled pyFEMM (`<install>/pyfemm/femm.py`) finds the engine only through `FEMM_DIR`; it does
  not search the default install folders (`RuntimeError: Cannot find femm_headlessw executable`).
- Launch of `femm_headlessw --port N` to first reply: ~0.5 s.

**Problem info, meshing, solving**

- `mi_getprobleminfo()` returns `[type (0 planar, 1 axi), frequency Hz, depth in problem units,
  length unit in m]`, e.g. `[0, 0, 100, 0.001]`; `mo_getprobleminfo()` gives the same but depth in
  metres (`0.1`). `ei_/hi_getprobleminfo()` and `ci_getprobleminfo()` return three values
  `[type, depth, length unit in m]`: the current-flow one has no frequency field.
- `mi_getboundingbox()` returns `[x_min, x_max, y_min, y_max]` (nothing for an empty model).
- `mi_createmesh()` on an unsaved model fails with `File must be saved before creating mesh`; after a
  save it returns nothing (no element count). Counts come from `mo_numnodes/mo_numelements` after a solve.
- A region without a block label stops the solver: `Solver failed: a region has no material assigned
  ... (exit code 10)`. `mi_loadsolution()` without a solution: `No results file: <path>.ans`.
- After `mi_close()` any `mi_*` call fails with `No current magnetics input in focus`.
- Speed: thick-solenoid self-test, 8914 elements, axisymmetric magnetostatic: 0.06-0.1 s solve.

**Post-processing**

- `mo_getpointvalues` reports `Je` and `Js` in **MA/m^2** (a 500-turn, 1 A coil of 200 mm^2 gives
  `2.5`). It returns an empty reply for a point outside the mesh (also inside an air-gap annulus).
- `mo_getallelements()` returns 7 values per element `n1, n2, n3, cx, cy, area, group` with
  **1-based** node indices; `mo_getallb()` 2 values per element; `mo_getallnodes()` 2 per node.
- pyFEMM helpers such as `mo_getb` are not engine commands: over the wire `name 'mo_getb' isn't defined`.
- `mo_blockintegral(2)` returns one value; `eo_blockintegral(0)` (stored energy) returns two values `[W, 0]`.
- `xo_makeplot(type, npts, file, 0)` works headless, writes a text file with a header line
  (`Position, |B|`) and `x, y` rows, and returns `npts`. Without a contour: `No contour defined for makeplot`.
- `mi_modifymaterial` propnum 1 = mu_x, 5 = sigma, 8 = lamination fill (checked in the saved `.fem`).
- `mi_selectlabel/selectnode` return the picked coordinates; `mi_selectsegment/selectarcsegment`
  return `[x1, y1, x2, y2]` of the picked edge.

**Air-gap element (sliding band)**

- `mi_addboundprop(name, 0,0,0,0,0,0,0,0, 6, inner_angle, outer_angle)` (12 args) assigned to both
  concentric arcs works, but the annulus needs a `<No Mesh>` block label (otherwise the solver error
  above). `mo_getgapb`, `mo_gapintegral`, `mo_getallgapb` and `mo_getallgapharmonics` then work:
  2-pole N42 rotor, 1 mm gap, iron stator: Br = 1.217 T at 0 deg, torque ~6e-6 N m.
- `mo_getallgapharmonics` row index = harmonic number (row 1 carried the 1.2165 T fundamental).
- An unknown air-gap boundary name is **not** an error: every gap command returns zeros.

**Screenshots**

- `mi_savebitmap` / `mo_savebitmap` return success in the headless engine but write **no file**. In
  `femm_gui` (`femm_session_open(headless=False)`) they write PNG (1994x1330 RGBA) or BMP.
  `mo_savemetafile` writes nothing in either.
- After `mi_loadsolution` the post-processor window has the focus: `mi_savebitmap` captures the
  solution plot until `mi_setfocus("<document stem>")` is called.
- `mo_showdensityplot(1, 0, 0, 0, "bmag")` draws a legend that reads 0 everywhere; legend `-1`
  (FEMM defaults) auto-scales correctly and adds flux lines.

**Accuracy spot checks (tests/live/test_live_core.py)**

- Thick solenoid centre field: 0.695 % above the analytic value (mi_makeABC open boundary).
- Parallel-plate capacitor (eps_r 4): conductor charge and `eo_blockintegral(0)` energy within 1 %.
- Heat-flow slab and current-flow strip: |F| and |J| within 1 % of k dT/L and sigma V/L.

Resolves from section 9: the `ei_/hi_/ci_getprobleminfo` layout, three `mi_modifymaterial` indices,
and the `xo_makeplot` return value.

## Verified by the engineering build

Observed live on FEMM 5 build 06Oct2026 (Windows, `femm_headlessw.exe`) while building the
experiments, health rules and file parser. Numbers come from `tests/test_experiments.py`,
`tests/test_health.py` (`-m live`) and `examples/`.

**Solution files (.ans and the other physics)**

- The element order in the `.ans` `[Solution]` section is the order of `mo_getallelements`; node
  indices are 0-based in the file and 1-based over IPC. Element B computed from the nodal A of a
  planar `.ans` (Bx = dA/dy, By = -dA/dx, coordinates in metres) matches `mo_getallb` to print
  precision, so the `.ans` element -> block-label column can be combined with live bulk arrays.
- DC magnetostatic node rows have 4 columns; element rows have 8 (DC) or 7 (time-harmonic) columns.
  The three edge columns are 0-based indices into `[BdryProps]`, -1 for none.
- `.res`, `.anh`, `.anc` written by `ei_/hi_/ci_analyze` parse with the same reader: node rows have
  4, 4 and 5 columns, element rows 4.
- A block label given the material `"<No Mesh>"` is saved as a `[NumHoles]` row, not a block label.
- `mi_makeABC(n, R, x, y, 0)` adds a Dirichlet boundary named `A=0` (BdryType 0) and n shell
  materials `u1`..`un` with labels. The field inside the shells is not physical, so "field at the
  outer boundary is small" must not be judged inside them.

**Commands**

- `mo_getb`, `mo_geta`, `mo_geth`, `mo_getj`, `mo_getmu` are pyFEMM-side helpers: over IPC they
  answer `name 'mo_getb' isn't defined`. Use `mo_getpointvalues`.
- `mi_createmesh()` returns nothing over IPC (not the element count); use `mo_numelements` after a solve.
- `mo_groupselectblock(n)` calls accumulate (several groups can be selected before one
  `mo_blockintegral`); `mi_selectgroup(n)` clears the previous selection (the catalog summary records it as additive; the two observations conflict and have not been reconciled, so `femm_select` always clears first).
- `mo_close()` after each step of a sweep is accepted and the next `mi_analyze` +
  `mi_loadsolution` work normally. `mi_close()` followed by `opendocument(path)` works headless.
- A multi-line MicroPython snippet runs per case via `exec(open("<path>").read())`.
- `mi_smartmesh(0)` before meshing cut the SPM benchmark from 33.5k to 9.7k elements (same field to
  about 0.2 % in the gap, same flux linkage to 0.2 %).
- Rotating a group by +a and then -a leaves node coordinates rounded slightly differently, and the
  re-meshed model had 9786 instead of 9676 elements. Re-solve after restoring a swept geometry.

**Block integrals and forces**

- Linear C-core: block integral 2 (energy) = 17 (coenergy) = 1/2 psi I from
  `mo_getcircuitproperties` to all printed digits (0.0149452 J at 2 A).
- Weighted stress tensor force (18/19) vs virtual work dW'/dx from coenergy (17): 1.6 % RMS on the
  C-core over 1-3 mm gaps, 5 % on the axisymmetric coilgun (19 is the z-force there). WST torque
  (22) vs dW'/dtheta: 6.6 % RMS for cogging with 2 deg steps.
- The WST torque of a group and of its complement are equal and opposite almost by construction
  (complementary weights), so that is a weak check; virtual work is the independent one.
- `mo_getcircuitproperties` flux linkage includes turns and depth. For a series circuit with +N
  and -N turn labels the parser's net-turns sum is 0, which is correct.

**Periodic air-gap element (BdryFormat 6)**

- Geometry that works: two concentric circles (each two 180 deg arcs) carrying the same
  BdryFormat 6 boundary, with a `"<No Mesh>"` label in the thin annulus between them. Without that
  label the solver fails with `a region has no material assigned`.
- `mi_modifyboundprop("AGE", 10, angle)` rotates the inner side (the rotor) by `angle` degrees and
  the mesh does not change between steps. `mo_gapintegral("AGE", 0)` returns the torque as one value.
- Sign: a positive inner angle turns the rotor counter-clockwise. Measured on the ipm template
  (rotor nodes turned by +angle about the origin for display, solution A read from the .ans): A on
  the inner gap circle matches A on the outer circle at the same displayed position to 0.03 % of
  the A range at 18 and 33 deg; with the opposite sign it misses by 36 % and 56 %
  (`animation.rotation_frames`; FEMM 5 install used for 0.3.x, build number not recorded).
- The WST block integral (22) on the rotor reads about 1e-16 N*m across an air-gap element. Use
  `mo_gapintegral` for torque with this route.
- Against the rotate-and-re-mesh route on the same 12-slot / 4-pole SPM: cogging peak to peak
  0.3835 vs 0.3824 N*m (0.3 %), back-EMF fundamental 9.977 vs 9.973 V. Each step took 0.19 s vs
  0.15 s (the rotate figure includes re-meshing).
- Not exercised here (0.1.0): `mo_getgapharmonics` / `mo_getallgapb` in the experiments. The
  antiperiodic air gap (BdryFormat 7) was measured in 0.2.1 (section "Sector models"), the
  outer-angle property (propnum 11) in 0.3.0 (section "Air-gap element with the rotor outside").

**Accuracy against analytic references**

- C-core (planar, linear iron mu_r 2000, two 1 mm gaps): gap B 0.238 T vs 0.2405 T; force -9.74 N vs
  -9.21 N (two-gap B^2 A / 2 mu0); L 7.47 mH vs 4.81 mH (the formula ignores fringing and slot leakage).
- Thick solenoid (coilgun coil, inches, axisymmetric, ABC R = 4 in): centre B 0.2305 T vs 0.2289 T (+0.7 %).
- Round copper wire (r 5 mm, A = 0 at 50 mm, 1 m deep): L_dc 0.509 uH vs 0.5105 uH; R(f) vs the
  exact Bessel internal impedance: 0.0 % at 1-100 Hz, 0.1 % at 1 kHz, 0.4 % at 3 kHz, 1.3 % at
  10 kHz (0.25 mm mesh, skin depth 0.66 mm). 1/2 Re(V conj I) equals block integral 6 (total
  losses) to 0.00 %, so circuit phasors are peak amplitudes.
- SPM (N42 linear, mu_r 1.05, Hc 994529 A/m -> Br 1.312 T): gap B 0.862 T vs 0.843 T
  (Br lm / (lm + mu_r kc g)); PM flux-linkage fundamental 47.6 mWb vs 51.0 mWb (51.5 with the library N42's Br 1.312 T instead of 1.30; flat-gap
  estimate); Ld 0.427 mH, Lq 0.421 mH; mutual inductances reciprocal to 0.4 %. Mean torque at
  iq = 10 A over 0-30 deg (13 points) is 1.425 N*m against 1.428 N*m from 3/2 p (psi_d iq - psi_q
  id) with the FEM flux linkages (0.2 %). Until 0.3.0 the summary averaged all 13 rows, counting
  the repeated end point twice, and read 1.415 N*m (0.9 %); it is now the trapezoidal mean over
  the swept angle (re-measured 0.3.0: 1.415440 by the old rule, 1.424892 by the new one). At a single rotor position the dq formula is off by 12 % because the EMF has
  27 % THD. Magnet operating point B_m/Br 0.70, Pc 2.5.
- Library materials used: `N42` is linear (no B-H points); `M-19 14 mil` is nonlinear with
  sigma 1.923 MS/m; `Copper` is 58 MS/m.

**Timings (this machine)**

- Engine launch about 0.55 s. Solves: 15k-element planar C-core 0.13-0.20 s, 9.7k-element SPM about
  0.15 s per rotor step including re-mesh, 10.7k-element AC wire 0.13 s.
- Full SPM example (cogging with 2 methods, back-EMF, Ld/Lq, loaded torque, PM check, report, about
  130 solves): 24.5 s. Live engineering tests: about 20 s.

**Concurrency**

- If another client is already connected to an engine's port, a second connect gets
  `femm-qt is already connected to another client`. Tests and examples pick their own free port
  (`ipc.pick_free_port(49xxx)`) so that they can run next to other sessions.

## Settled in 0.2.0 (verified live on FEMM 5.0 build 06Oct2026)

Measured with the suite on Windows, headless; scripts in the 0.2.0 engineering notes.

- **force_vs_position restore state.** After `femm_experiment_force_vs_position(groups=[1],
  dy=0.25, steps=5)` on the ccore benchmark the saved model's bounding box is unchanged, and the
  loaded solution is the one at the saved position: |B| at the gap probe 0.238047886 T and WST Fy
  -9.739062903 N, identical to all printed digits before and after. The experiment re-solves the
  restored model (`left_solved: true`); if that last solve fails the result says
  `left_solved: false`, the session has no solution and the reply carries `next: femm_solve(...)`.
  The sweep uses moves and their exact inverse, so no drift was seen at 9-10 significant digits.
- **WST torque (block integral 22): about the origin, counter-clockwise positive.** The ccore
  armature (group 1, Fx 0.0104 N, Fy -4.6017 N, T22 -0.000344 N*m) was translated with the whole
  model by +100 mm in x: T22 became -0.460520 N*m against x*Fy - y*Fx = -0.460516 N*m predicted
  for torque about (0, 0) (unchanged if it were about the body). So T22 = sum of r x F about the
  origin, positive counter-clockwise (+z), the same sense as a positive `mi_moverotate` angle; the
  experiments' `center` argument only sets the rotation centre of the move, not the torque centre.
  Put the rotor axis at the origin.
- **Planar conductor results are totals over the depth.** Coax a = 1 mm, b = 10 mm, depth 100
  mm, 1 V: `eo_getconductorproperties("in")` charge 2.4221e-12 C vs 2 pi eps0 / ln(b/a) x depth =
  2.4161e-12 C (C/m would be 2.4161e-11). Heat flow, same geometry, k = 1 W/(m K), dT = 1 K:
  `ho_getconductorproperties` heat flux 0.27355 W vs 2 pi k dT / ln(b/a) x depth = 0.27288 W. Both
  0.25 % (mesh). Current flow: a 20 x 10 mm slab, sigma 1 S/m, 1 V across 20 mm, depth 100 mm:
  `co_getconductorproperties` current 0.0500 A = sigma V / L x height x depth (per metre would be
  0.5). Divide by the depth (in metres) for per-metre values.
- **Unassigned outer edges are zero-normal-flux (natural) boundaries** in heat flow and
  electrostatics: a 20 x 10 mm slab with T (or V) = 1 on the left edge, 0 on the right and nothing
  on the top and bottom gives 0.75000 / 0.50000 / 0.25000 at x = 5 / 10 / 15 mm, at the top and
  bottom edges alike (linear profile, no flux through the free edges).
- **femm_build_benchmark("ccore", params={"gap": g}) sets each of the two gaps to g** (one
  armature bar over both legs). With gap = 1.5 mm, |B| at the centre of the left and right gap:
  0.16090 / 0.16077 T. The analytic estimate uses the total gap 2g.
- **Brace in a parametric template.** Templates are formatted with Python `str.format(**params)`
  in the server, before FEMM sees them: `"d = {'a': 1}"` fails that case with
  `KeyError: "'a'"`, a missing key `{J}` with `KeyError: 'J'`; the error is recorded in
  `summary.errors` for that case and the other cases still run (the base model is re-opened per
  case). Doubled braces `{{'a': 1}}` work.
- **Renaming a circuit drops its label links.** `mi_modifycircprop("coil", 0, "X")` on the ccore
  benchmark leaves circuit `X` with no block labels in the saved file (0 turns); a circuit added
  with `mi_addcircprop` has none either until labels are assigned. Such a circuit reads psi = 0, so
  the experiments refuse it (pre-flight) and `energy_vs_flux_linkage` fails 0 = 0 with a current.
- **Command drift on build 06Oct2026.** Every pre-processor (`mi_/ei_/hi_/ci_`) and magnetics
  post-processor (`mo_`) command the engine defines is in `data/commands.json`; the catalog
  entries the engine lacks are all the pyFEMM-only helpers already flagged `pyfemm_only`
  (`mi_setcurrent`, `mi_addbhpoints`, `*_snapgridon/off`, `*_hidenames`, `mo_getb` ...). The
  pyFEMM binding shipped with this build matches the catalog (`tests/test_catalog_vs_pyfemm.py`).

## Sector models (verified live on FEMM 5.0 build 06Oct2026; 0.2.1)

`femm_build_benchmark("spm", params={"sector": N})` draws 1/N of the 12-slot 4-pole SPM benchmark
with the same dimensions, winding and rotor orientation: one periodic (2 poles per sector) or
antiperiodic (1 pole per sector) boundary per region crossed by each radial cut line, and an
(anti)periodic air-gap element (`AGE`, BdryFormat 6 / 7) spanning the sector. Experiments on it
use `method="age"`.

- **Rotate-and-remesh does not work on a sector.** Rotating the rotor turns its radial cut lines
  away from the stator's, so the periodic pairs stop matching. Measured (1/2 and 1/4 sectors,
  rotor group 1 rotated about the origin in 2.5 deg steps): the solves at 2.5 / 5 / 7.5 deg still
  run (gap torque within 1.1 % of the full machine on the AGE route), at 10 deg the solver stops
  with `a region has no material assigned` (exit code 10); a single 15 deg step fails the same
  way. The document stays usable (save and re-solve work). The builder refuses `rotor_method="rotate"` with a sector and, since the 0.2.1 review,
  the experiments refuse `method="rotate"` on any detected sector before moving geometry (hint:
  `method="age"`, `gap_boundary`). The air-gap element route works.
- **Scale rule, measured** (full machine, AGE route, vs N = 2 periodic and N = 4 antiperiodic
  sectors; same experiment settings; elements 10592 / 5270 / 2636):

  | Quantity (phase A) | Full machine | N = 2 sector x factor | diff | N = 4 sector x factor | diff |
  |---|---|---|---|---|---|
  | open-circuit flux linkage, fundamental (Wb) | 0.0476384 | 0.0238199 x 2 = 0.0476398 | +0.003 % | 0.0119104 x 4 = 0.0476416 | +0.007 % |
  | back-EMF fundamental at 1000 rpm (V peak) | 9.97737 | 4.98883 x 2 = 9.97766 | +0.003 % | 2.49451 x 4 = 9.97804 | +0.007 % |
  | line-line EMF fundamental (V) | 17.2795 | 8.64036 x 2 = 17.2807 | +0.007 % | 4.32059 x 4 = 17.2823 | +0.017 % |
  | cogging peak to peak, `mo_gapintegral` (N m) | 0.383545 | 0.383385 x 1 | -0.042 % | 0.383439 x 1 | -0.027 % |
  | mean torque, id = 0, iq = 10 A, 0-30 deg, 4 points (N m; trapezoidal sweep mean since 0.3.0) | 1.42301 | 1.42317 x 1 | +0.011 % | 1.42352 x 1 | +0.036 % |
  | self inductance at 5 A (H) | 3.73903e-4 | 1.87090e-4 x 2 = 3.74180e-4 | +0.074 % | 9.35794e-5 x 4 = 3.74318e-4 | +0.111 % |
  | DC resistance of A, V / I (ohm) | 0.0229885 | 0.0114943 x 2 = 0.0229885 | 0.000 % | 0.0057471 x 4 = 0.0229885 | 0.000 % |
  | AC resistance of A at 50 Hz, Re V / I (ohm) | 0.0245646 | 0.0122827 x 2 = 0.0245653 | +0.003 % | 0.0061416 x 4 = 0.0245665 | +0.008 % |
  | coil resistive loss, block integral 4, DC (W) | 3.44828 | 1.72414 x 2 = 3.44828 | 0.000 % | 0.86207 x 4 = 3.44828 | 0.000 % |
  | coil resistive loss, 50 Hz (W, peak phasors) | 1.72414 | 0.86207 x 2 = 1.72414 | 0.000 % | 0.43103 x 4 = 1.72414 | 0.000 % |

  At one loaded position (5 deg, iq = 10 A) block-integral coenergy and energy of the sector are
  1/N of the full machine (ratios 2.00005 / 4.00024 and 1.99998 / 3.99986) and |B| in the gap is
  the same (0.1844 / 0.2551 T components, within 0.3 %).
  (Resistance and loss rows: iq = 10 A at 5 deg, magnetostatic and 50 Hz solves.)
- So, measured: **flux linkage, EMF, Ke, coenergy, energy, circuit resistance and coil resistive
  loss of a sector are x N within 0.05 %, inductance x N within 0.12 %** (each series circuit holds
  one sector's coils), **the air-gap element torque (`mo_gapintegral(..., 0)`) of a sector is
  already the full-machine torque (x 1, within 0.05 %)**, flux density, currents and angles are
  x 1. Unmeasured: iron (hysteresis / eddy) losses, expected x N because block integrals cover only
  the drawn blocks.
  The weighted-stress-tensor torque (block integral 22) on the rotor of an AGE model reads ~0
  (1e-16 N m, full and sector alike): the air-gap element encloses the rotor; use
  `mo_gapintegral` there.
- What the experiments do with it since 0.2.1: on a sector whose angle divides 360, rows and
  summary stay as drawn and the result adds `full_machine` = {factor N, rule, summary (scaled
  keys), notes}; derived torques are put on the full-machine footing of the gap torque (virtual
  work from N x coenergy, dq torque from N x psi), so the torque checks compare like with like
  (before 0.2.1 `mean_torque_vs_dq` failed on sectors by the factor N). A sector torque from the
  weighted stress tensor (`inductance` with `torque_groups` on a sector) has no measured scale: it
  is left out of `full_machine` and the dq torque check is not applicable. `full_machine.columns`
  and `notes` name the footing of every row column and summary key (already full-machine, as
  drawn, same for both). On a sector whose angle does not divide 360 no factor exists: no
  `full_machine`, and the checks that would compare torque or an analytic estimate with flux
  linkage / coenergy (`mean_torque_vs_dq`, `torque_vs_virtual_work`, `torque_fem_vs_dq`,
  `psi_pm_vs_analytic`) are not applicable.

## Machine templates (0.3.0; measured on the FEMM 5 install of the 0.2.x live suite, build 06Oct2026)

`femm_template_build("ipm" | "spm_outer")` with default parameters; numbers from
`tests/live/test_live_templates.py` (windows, headless).

- **Block mesh size is in problem units.** The same disc (r = 5.08 mm / 0.2 in) with
  `mi_setblockprop(..., automesh=0, meshsize, ...)` = 0.508 in a millimetre document and 0.02 in an
  inch document meshed to 2082 and 2120 elements. It acts as a maximum: with 0.508 mm the mean
  element (equilateral edge 0.30 mm) is finer, set by the boundary discretisation; with 0.02 mm the
  edge is 0.0199 mm.
- **Outer rotor, d-axis.** With the stator inside and magnet 0 at 0 deg magnetised radially
  *outward* (flux crossing the gap outward, as for the north pole of an inner rotor), phase A carries
  the maximum positive open-circuit flux linkage at rotor angle 0 and B = C = -A / 2 (0.04269 /
  -0.02248 / -0.02250 Wb on the first spm_outer draft): the phase-axis convention of
  `spm_slot_phases` holds for an inner stator without a sign change.
- **Air-gap element torque on an IPM.** With the rotor inside an `AGE` element the WST block integral
  on the rotor reads ~1e-15 N m (as on the SPM) and `femm_health_check` with rotor / stator groups
  reports `torque_action_reaction` FAIL (rotor ~0 vs stator WST -0.004 N m); run it without rotor
  groups on AGE models. The `mo_gapintegral` torque is consistent with the flux linkages: the mean
  over 60 deg elec equals 3/2 p mean(psi_d i_q - psi_q i_d) to 0.01 % (table below), and the 60 deg
  elec window of the q = 2 machine gives the full-period mean to 0.008 % (4.44736 vs 4.44773 N m).
- **Rotate-and-remesh on the outer rotor** (spm_outer, WST torque on the rotor, 18.8k elements, 0.35 mm
  gap mesh): mean torque vs the dq formula 1.3 % (AGE route on the ipm: 0.01 %). Cogging over 0.3 deg
  steps: `cogging_vs_virtual_work` 27 % RMS (tolerance 15 %, FAIL) while the cogging itself repeats
  to 3.8 % of peak to peak over two periods; re-meshing noise in the coenergy difference dominates at
  such small steps. (Superseded in 0.3.0: spm_outer now uses an air-gap element with the rotor on
  its outer side by default, see "Air-gap element with the rotor outside" below; `rotor_method =
  'rotate'` keeps the drawing measured here.)
- **Measured with the defaults** (24-slot / 4-pole IPM with V and flat magnets, 12-slot / 10-pole
  outer-rotor SPM, double-layer tooth coils; N42 linear, M-19 14 mil):

  | Quantity | ipm v | ipm flat | spm_outer (air-gap element, default) | spm_outer rotate-and-remesh (comparison) |
  |---|---|---|---|---|
  | elements, health verdict | 22418, CHECK | 21616, CHECK | 23740, CHECK | 18790, CHECK |
  | mean torque, id 0 / iq 10 A: FEM vs dq formula (N m) | 3.53545 / 3.53508 (+0.011 %) | 2.20646 / 2.20639 (+0.003 %) | 5.32365 / 5.32360 (+0.001 %) | 5.39330 / 5.32306 (+1.32 %; re-meshing moves the 4th digit between runs) |
  | mean torque, id -10 / iq 10 A (N m) | 4.44736 / 4.44734 (+0.0004 %) | 2.97903 / 2.97924 (-0.007 %) | not run | not run |
  | open-circuit psi fundamental, phase A (Wb); balance | 0.117369; 0.02 % | 0.0704972; 0.02 % | 0.071111; 0.04 % | 0.0710927; 0.01 % |
  | cogging period (deg), peak to peak (N m) | 15, 0.695 | 15, 0.266 | 6, 0.576 (41 steps over two periods; 0.554 with 31 over one) | 6, 0.721 (re-meshing noise, see below) |
  | Ld / Lq at id = +5, iq = 5 A (mH) | 2.131 / 5.352 | 2.654 / 5.392 | 0.9374 / 1.0145 | 0.9373 / 1.0194 |
  | Lq / Ld at id = +5 / -5 A | 2.51 / 2.48 | 2.03 / 2.24 | 1.082 / 0.995 | 1.088 / 0.999 |
  | psi_pm FEM / estimate | 0.951 (tolerance 25 %) | 0.979 (25 %) | 0.969 (20 %) | 0.969 (20 %) |
  | gap B1 FEM / estimate | 0.941 (25 %) | 0.969 (25 %) | 0.979 (15 %) | 0.978 (15 %) |

  The spm_outer headline is the default drawing (air-gap element, rotor outside, gap_side='outer');
  the last column is the rotate-and-remesh drawing (
otor_method='rotate'), whose cogging at the
  default 0.35 mm gap mesh is re-meshing noise (section "Air-gap element with the rotor outside").
  The spm_outer Lq / Ld of 1.09 at +5 A (magnetising) is the steel's nonlinearity around the PM
  operating point: 1.00 at -5 A, 1.054 at 1 A. A first draft with deep parallel slots in the inner
  stator (tooth roots 4.7 mm under a 1.1 T gap) saturated (1.7 % of the steel above 1.8 T) and gave
  Lq / Ld = 1.85 and psi_pm 0.79 of the estimate; the shipped defaults (shallower slots, larger
  radius) have 0.1 % of the steel above 1.8 T at no load (max 1.91 T). The IPM defaults: 0.7 % (v)
  and 0.6 % (flat), the saturated bridges (max 2.55 / 2.23 T).
- **`femm_health_check` over MCP sent numpy booleans as strings.** `saturation_steel.ok` (a numpy
  bool from comparing numpy values) reached the MCP client as `"True"` (a failing check would have
  read `"False"`, truthy in most clients); `health._check` now converts `ok` to a Python bool.

## Induction, inductor, transformer and solenoid templates (0.3.0; same install, build 06Oct2026)

`femm_template_build("induction" | "inductor_ei" | "transformer" | "solenoid")`; numbers from
`tests/live/test_live_templates2.py` and the development probes behind it (Windows, headless).

- **A conductor block in no circuit is a bar shorted by ideal end rings.** In a time-harmonic
  problem FEMM sets J = -j omega sigma A in a conductive block that belongs to no circuit, with no
  voltage-gradient term: each bar's net current is free. On the induction template at s = 0.05
  (2.5 Hz, 4 A peak) one bar carried 124 A peak while the block integral 7 (total current) over all
  28 bars was 0.010 A (0.003 A with a 0.2 mm gap mesh): the bar currents add to zero as a cage's
  must, without any constraint. This is the standard cage model (rotor frame, standstill, slip
  frequency).
- **Frequency 0 is magnetostatics, also with complex circuit currents.** `mi_probdef(0, ...)` with
  `mi_addcircprop("B", (-2-3.46j), 1)` solves a magnetostatic problem (the builder passes the real
  parts at slip 0). `torque_vs_slip` solves slip 0 time-harmonic at 1e-6 x f instead: bar loss
  2.7e-8 W, so the row is the s -> 0 limit of the same frozen-rotor quantity.
- **Steady-state WST torque (block integral 22) of a time-harmonic solve is the time average** and
  is consistent with the losses: at s = 0.05 the rotor torque 2.0865 N m x w_sync x s = 16.39 W vs
  bar resistive loss (block integral 4) 16.29 W (0.6 %); the stator WST torque is exactly opposite
  (complementary weights, so not an independent check). The circuit route 1/2 Re(sum V conj I) =
  total losses (block integral 6): 22.652 W vs 22.652 W (0.2 mm gap mesh probe). With the laminated
  M-19 (d_lam 0.3556 mm) the rotor iron loss at the slip frequency is 3e-4 W, negligible.
- **Gap mesh sets the zero-slip torque.** No bar current flows at s -> 0, yet the WST torque of the
  frozen rotor read 0.0271 N m (1.1 % of the 2.48 N m peak) with a 0.2 mm gap mesh (2.5 elements
  across the 0.5 mm gap, 40.5k elements, 4.6 s per solve), 0.0086 N m (0.35 %, 60k, 13 s) with 0.15 mm,
  -0.0007 N m with 0.125 mm and -0.0011 N m (0.05 %, 100k, 34 s) with 0.1 mm. The same offset (about
  0.03 N m) separated the WST torque from the bar-loss torque at small slip with 0.2 mm. Default
  0.15 mm.
- **Frozen rotor position at high slip.** At s = 1 the stator flux is mostly slot leakage and depends
  on where the bars sit relative to each phase's slots: |psi| of A / B / C 0.0323 / 0.0271 / 0.0269 Wb
  (18.5 % spread) on 36 slots / 28 bars at one position, 15-20 % at four positions across one bar
  pitch, 0.7 % when the four are averaged (`rotor_angles`). Up to s = 0.1 the spread is <= 2.1 % at
  one position. A bar count divisible by 3p (36 / 30 bars, p = 2) makes the frozen model symmetric
  for the three phases (spread <= 0.05 % at every slip). `torque_vs_slip` therefore reports
  `three_phase_flux_balance` above 3 % at a single position as informational (`ok: null`, with the
  spread and the hint to pass `rotor_angles_one_pitch`); it is a hard check only when `rotor_angles`
  averages two or more positions.
- **Air-gap power balance drifts with slip (cause not verified).** WST torque x w_sync x s vs bar
  loss, 36 slots / 28 semi-closed bars: -0.6 % at s = 0.05, -1.1 % at 0.2, -3.5 % at 0.5, -4.4 % at 1
  (0.15 mm gap mesh); -5.4 % at s = 1 with 0.1 mm, -5.1 % averaged over four positions, -4.3 % with a
  linear steel; closed bars -1.9 % at s = 1; 36 / 30 semi-closed bars -9.1 % at s = 0.5 and -11.7 %
  at s = 1. The torque from the stator flux linkages, sum 1/2 Re(j omega psi conj I) / w_sync,
  equals the bar-loss torque to 0.1 % at every slip (it is an energy balance of the same solution),
  so the gap is between the stress-tensor torque and the losses. Likely explanation (a hypothesis,
  not isolated by a measurement): the frozen-rotor model gives every stator space harmonic the
  fundamental's slip, so slot-harmonic rotor currents add bar loss that the fundamental's
  torque-per-loss rate does not convert. Consistent with it: the gap grows with slip, changes with
  the bar shape and bar count (which change the slot harmonics), and hardly with gap mesh, rotor
  position or saturation. Not done: a harmonic decomposition of the gap field or bar currents. The
  default (28 semi-closed bars) stays inside the 5 % tolerance at every slip.
- **Low-field steel has W' < W.** With M-19 or 1010 steel below roughly 1 T the coenergy (block
  integral 17) is below the energy (2): transformer template, M-19, open circuit: W'/W = 0.54 / 0.68
  / 1.27 / 1.84 at 0.05 / 0.1 / 0.2 / 0.3 A primary; inductor (1 mm centre gap): 0.984 at 1 A, 0.995
  at 5 A, 1.022 at 8 A. That is the initial-permeability rise of the B-H curve, not an error. Until
  0.3.0 `femm_health_check`'s `energy_equals_coenergy` rule reported FAIL for W' < 0.999 W in a
  nonlinear problem (seen on the inductor at 1 A, the transformer at 0.1 A and the solenoid at its
  defaults); it now reports W' < W in a nonlinear model as informational (`ok: null`, verdict CHECK)
  and keeps the strict W = W' (2 %) for linear models. The transformer default (0.2 A, about 1 T) is
  above the crossing.
- **Secant mutual inductances of a nonlinear core are not reciprocal at equal current.**
  `femm_experiment_inductance(["primary", "secondary"], current=0.1)` on the M-19 shell transformer
  (100 / 50 turns) gave M12 / M21 = 0.69: exciting the primary with 0.1 A puts twice the ampere-turns
  on the core. With a linear core M12 = M21 to 1e-13. M12 / M21 at one test current of 0.05 / 0.1 /
  0.2 / 0.4 / 1 A: 0.54 / 0.69 / 1.28 / 1.68 / 1.85 (shell), 0.57 / 0.71 / 1.38 / 1.77 / 1.87 (core);
  M12(0.1 A) = M21(0.05 A) = 0.18367 H exactly, i.e. reciprocal at equal ampere-turns. Since 0.3.0
  the `mutual_reciprocity` check is informational (`ok: null`) for a model with nonlinear B-H data
  and a hard 3 % check for a linear one, magnets or not: the SPM with its M-19 made linear
  (`mi_clearbhpoints`, mu_r 2000) and N42 magnets gives |M_AB - M_BA| / L below 1e-6 at 5 A
  (`tests/live/test_live_review_findings.py`).

- **An explicit `abc_radius` must enclose everything the builder draws inside the open boundary**,
  including the outside air label, or the solve stops with "a region has no material assigned".
  The farthest drawn point or label from the boundary centre (`templates_devices.*_abc_extent`) is
  the threshold exactly: 0.99 x fails and 1.01 x solves for ccore, inductor_ei (centre and all
  gaps), transformer (shell and core) and solenoid; validation asks for 1.1 x. round_wire's air
  annulus: 0.02 % of the wire radius fails to mesh, 0.1 % meshes (validation asks for 1 %). The
  induction rotor bridge (closed and semi-closed bars): 0.02 mm fails to mesh, 0.05 mm meshes
  (validation asks for 0.2 mm, the smallest web the templates draw).
- **Valid but slow** (same audit, defaults otherwise): a 0.02 mm air gap gives 148k elements and a
  6 s solve on spm, 100k / 209 s on induction (AC), 892k / 336 s on spm_outer, and the ipm solve
  did not finish within 300 s; spm with `stator_or` 1000 mm meshes 1.18M elements (42 s); spm_outer
  with 1000 poles 835k (47 s). These validate on purpose (no measured failure); the mesh sizes are
  parameters.

- **Mesh size estimate** (0.3.0, build 06Oct2026, 2026-12-02; `mesh_estimate.py`,
  `tests/test_mesh_estimate.py`). Element counts from `mi_analyze` + `mo_numelements`, against the
  pre-solve estimate (area / (0.43 h^2) + 2 P / h + 4 sum ds (1/w - 1/h) per labelled face, automesh
  size = node bounding-box diagonal / 70, 720 elements per planar `mi_makeABC` shell):

  | Case | FEMM 5 | Estimate | Ratio |
  |---|---:|---:|---:|
  | spm / ipm v / ipm flat / spm_outer defaults | 9,676 / 22,418 / 21,616 / 23,740 | 9,826 / 20,988 / 20,431 / 19,722 | 1.02 / 0.94 / 0.95 / 0.83 |
  | induction / inductor_ei / transformer defaults | 59,799 / 18,130 / 19,226 | 50,851 / 16,197 / 19,303 | 0.85 / 0.89 / 1.00 |
  | solenoid / ccore / coilgun / round_wire defaults | 15,792 / 15,074 / 9,855 / 10,750 | 8,896 / 14,020 / 6,646 / 12,517 | 0.56 / 0.93 / 0.67 / 1.16 |
  | spm sector 2; spm_outer rotate | 5,270; 18,790 | 4,795; 20,688 | 0.91; 1.10 |
  | spm mesh_gap 0.1; mesh_iron = mesh_coil = 0.8; ipm mesh_gap 0.15 + mesh_magnet 0.4 | 76,320; 30,970; 56,908 | 75,138; 35,233; 56,210 | 0.98; 1.14; 0.99 |
  | transformer mesh 0.3; round_wire mesh_wire 0.05 | 47,760; 84,009 | 51,533; 83,657 | 1.08; 1.00 |
  | gap 0.05 mm: ccore / inductor_ei / solenoid | 17,428 / 18,708 / 16,011 | 26,186 / 22,291 / 11,206 | 1.50 / 1.19 / 0.70 |
  | gap 0.02 mm: spm / induction / spm_outer | 148,158 / 100,281 / 891,974 | 220,288 / 110,026 / 495,024 | 1.49 / 1.10 / 0.55 |
  | spm_outer 1000 poles; spm stator_or 1000 mm | 834,616; 1,176,373 | 529,767; 1,180,584 | 0.63; 1.00 |

  Solve times on the same machine: 148k 5.4 s, 835k 25 s, 1.18M 38 s (magnetostatic); induction
  (50 Hz time-harmonic) 60k 10 s, 100k 123 s; spm_outer gap 0.02 mm 205 s. ipm with a 0.02 mm gap
  gave no solution within 900 s (stopped; no element count; estimate 407k, so it warns).
  With smart mesh on (FEMM 5's default) an automesh square meshes to about 9,100 elements whatever
  its size (10, 100, 1000 mm); with smart mesh off the same square is 2 elements. `templates.build`
  warns above 200k estimated elements (about 8 s per static solve, 4 min for a 31-step cogging run;
  the estimate is within a factor 1.85 of FEMM's count on these cases).

- **Measured with the defaults** (`tests/live/test_live_templates2.py`):

  | Template | Quantity | Measured | Criterion |
  |---|---|---|---|
  | induction (36 / 28 semi-closed, 4 A, 50 Hz) | T w_sync s / bar loss - 1 at s = 0.005 / 0.01 / 0.02 / 0.03 / 0.05 / 0.1 / 0.2 / 0.5 / 1 | +3.13 / +2.52 / +1.83 / +1.26 / +0.63 / +0.06 / -1.06 / -3.48 / -4.38 % | 5 % |
  | | torque from flux linkages / from bar loss - 1 | 0.005 % (s <= 0.1) to 0.05 % (s = 1) | (route agreement) |
  | | peak torque, slip at peak; T(s = 0) / peak; T(s = 1) | 2.4803 N m at s = 0.03; 0.35 %; 0.1336 N m | < 1 %, one maximum |
  | | phase flux spread, one position, s = 0 ... 0.1 / 0.2 / 0.5 / 1 | 0.29-2.09 % / 4.90 / 12.6 / 18.5 % | 3 % |
  | | phase flux spread, averaged over 4 positions, s = 0.2 / 0.5 / 1 | 0.28 / 0.51 / 0.71 % | 3 % |
  | | elements; femm_health_check | 59923; PASS | not FAIL |
  | | one bar's current; sum over 28 bars (s = 0.05) | 124.07 A; 0.010 A | ~0 |
  | | psi_A at s -> 0, FEM / L_m I | 0.971 | 15 % |
  | inductor_ei, linear:2000, 1 A | W / (1/2 L I^2) - 1; W' / W - 1 | 5e-14 / 6e-14; 0 | 0.1 % |
  | | L / estimate, gap "center" / "all" | 5.788 / 5.975 mH = 0.969; 3.361 / 3.351 mH = 1.003 | 15 % |
  | | L without fringing / L | 0.815 / 0.724 | (fringing matters) |
  | inductor_ei, M-19 | L secant at 1 / 5 / 10 / 15 / 20 / 30 A | 5.955 / 6.035 / 5.595 / 4.254 / 3.404 / 2.463 mH | falls with I |
  | transformer shell / core (M-19, 0.2 A) | open circuit psi2 / psi1 / (N2 / N1) - 1 | -0.016 % / -0.031 % | 1 % |
  | | leakage 2W / I1^2 (= flux route to 1e-6) / window formula | 0.12021 / 0.11729 mH = 1.025; 0.11605 / 0.11804 mH = 0.983 | 10 % / 15 % |
  | | femm_health_check (open circuit) | CHECK / CHECK | not FAIL |
  | transformer, linear:2000 | M12 / M21 - 1; coupling k | 7e-14 / -3e-13; 0.9996 / 0.9994 | 0.5 % |
  | inductor_ei / solenoid defaults (M-19 / 1010) | W' / W; femm_health_check | 0.9839 / 0.9798; CHECK / CHECK (energy_equals_coenergy informational) | not FAIL |
  | solenoid (2 mm gap, 400 At) | WST force / estimate | 2.4610 / 2.3079 N = 1.066 | 25 % |
  | | WST vs virtual work over 2.0 -> 0.4 mm, 0.2 mm steps | 3.64 % RMS of the peak (28.99 N); end point 28.99 vs 26.06 N | 5 % RMS |
  | | force along the stroke | 2.46, 2.92, 3.50, 4.34, 5.55, 7.40, 10.48, 16.31, 28.99 N | rising |

## Air-gap element with the rotor outside; the `<No Mesh>` annulus (0.3.0; same install, build 06Oct2026)

Probes on the default spm_outer (12 slots / 10 poles, 1 mm gap) drawn with a periodic air-gap
element 'AGE' between circles at 0.4 and 0.6 of the gap, the rotor (magnets, back iron, rotor-side
gap air) outside it, compared with the same machine by rotate-and-remesh (WST torque on the
rotor); `tests/live/test_live_spm_outer_age.py` repeats them.

- **Which property turns which side.** `mi_modifyboundprop("AGE", 11, a)` (outer angle) turns the
  outer side by +a degrees, counter-clockwise; propnum 10 (inner angle) turns the inner side.
  Only the relative angle enters the solution: inner = -1 deg and outer = +1 deg gave the same gap
  torque to all printed digits (0.215802 N m), so did inner = -1.5 and outer = +1.5 deg with the
  loaded currents (-5.046679 N m). Cogging gap torque at outer = +1 deg: +0.2158 N m; at outer =
  -1 deg: -0.2190 N m; rotate-and-remesh rotor WST at +1 / -1 deg: -0.2132 / +0.2432 N m.
- **Sign of `mo_gapintegral`.** It is the torque on the INNER side of the element,
  counter-clockwise positive (on an inner-rotor machine that is the rotor torque). With the rotor
  outside it is minus the rotor torque: id = 0, iq = 10 A at rotor angle 0: gap integral -5.2896
  N m, rotor WST (rotate-and-remesh) +5.3491 N m; the WST block integral on the rotor across the
  element reads 0 (-0.000000). The experiments take `gap_side='outer'` (template metadata
  `air_gap_rotor_side`), step propnum 11 and negate the gap torque.
- **Cogging, air-gap element vs rotate-and-remesh** (31 steps over the 6 deg period, open circuit):

  | gap mesh (mm) | p-p AGE (N m) | p-p rotate (N m) | AGE / rotate - 1 | RMS diff / p-p | AGE: RMS(T - dW'/dtheta) / p-p | rotate: same |
  |---|---|---|---|---|---|---|
  | 0.35 (default) | 0.5543 | 0.7860 | -29.5 % | 10.8 % | 4.0 % | 21.6 % (`cogging_vs_virtual_work` FAIL) |
  | 0.2 | 0.5376 | 0.5373 | +0.05 % | 0.7 % | 4.2 % | 11.3 % |
  | 0.1 | 0.5234 | 0.5212 | +0.4 % | 0.4 % | 4.3 % | 7.7 % |

  The rotate-and-remesh cogging at the default gap mesh is re-meshing noise (its virtual-work check
  fails; the earlier 0.721 N m was such a run); with a fixed mesh the air-gap element is smooth at
  every mesh and converges from above (0.554 / 0.538 / 0.523 N m). Default kept at 0.35 mm.
- **Mean torque** at id = 0, iq = 10 A over one electrical period (73 points): AGE 5.32365 N m vs
  the dq formula from the FEM flux linkages 5.32360 N m (+0.001 %); rotate-and-remesh 5.39499 N m
  (+1.35 % vs its dq value); AGE / rotate - 1 = -1.3 %.
- **Animation.** With `gap_side='outer'` the displayed outer nodes are turned. At open circuit the
  |B| of the rotor-side elements (which belong to the rotor's mesh) changed by 1.3 % between frames
  0 and 18 deg, the stator teeth by 17 %: the mesh outside the element is the rotor's frame.
- **The `<No Mesh>` label of the annulus is required, and both AGE templates have it.** The ipm
  template and the spm benchmark (`rotor_method='age'`) place a `<No Mesh>` label at mid-gap; FEMM
  saves it as a `[NumHoles]` row, not in `[NumBlockLabels]`, so a parser or preview that lists only
  block labels does not show it (the likely source of the report that the ipm annulus had none).
  Deleting it (`mi_selectlabel` + `mi_deleteselectedlabels`): both models fail to solve with
  `a region has no material assigned` (exit code 10). With it: ipm 22418 elements, 0 element
  centroids between the two AGE circles, gap torque -0.000253 N m at no load; spm 10592
  elements, 0 in the annulus, 0.00131 N m. The fact above ("the annulus needs a `<No Mesh>` block
  label") stands; nothing in the templates was wrong.
- **Cogging needs >= 13 samples per period for the virtual-work check.** SPM benchmark (defaults,
  rotate-and-remesh, one 30 deg period): 9 steps `cogging_vs_virtual_work` 32.7 % RMS (FAIL, p-p
  0.3390 N m), 13 steps 10.1 % (PASS, 0.3766 N m), 31 steps 3.7 % (PASS, 0.3825 N m). The Studio's
  minimum is 13; `experiments.cogging` warns below 13 samples per period.
- **Virtual-work check on the air-gap-element route (measured, not enabled).** `cogging_vs_virtual_work`
  (RMS(T - dW'/dtheta) / p-p, 15 %) runs on rotate-and-remesh only. Computed for `method='age'`
  (one cogging period, open circuit):

  | model (AGE) | 13 steps | 31 steps |
  |---|---|---|
  | spm benchmark, full | 19.1 % FAIL (p-p 0.3702 N m) | 6.5 % PASS (0.3835) |
  | spm benchmark, 1/4 sector | 19.1 % FAIL (0.3700) | 6.5 % PASS (0.3834) |
  | ipm v | 7.9 % PASS (0.6634) | 2.5 % PASS (0.7029) |
  | ipm flat | 3.8 % PASS (0.2509) | 1.3 % PASS (0.2653) |
  | spm_outer | 9.8 % PASS (0.5426) | 7.5 % PASS (0.5543) |

  On the SPM benchmark 13 steps (2.5 deg) are too coarse for the AGE route even though they pass
  with rotate-and-remesh (10.1 %); why the two routes differ at 13 steps was not investigated.
  Enabling the check for the air-gap element would turn the 13-step SPM runs of the live suite
  (tests/test_experiments.py, tests/live/test_live_sector.py) into FAILs, so it stays off.

## dq maps, torque-speed envelope and efficiency estimate (0.3.0; same install, build 06Oct2026)

`experiments_dqmap.dq_map` / `efficiency_map` (`femm_experiment_dq_map`, `femm_experiment_efficiency_map`);
`tests/live/test_live_efficiency_map.py` repeats the numbers below. Default 7 x 7 grid (id -i_max..0,
iq 0..i_max), 3 rotor positions per point, air-gap element, Studio default limits
(`offers.pm_drive_defaults`: i_max from 6 A/mm^2 RMS in the slot copper, v_dc for a no-load EMF of
1/1.3 of the limit at 3000 rpm), resistance from `winding_from_template` (semicircular end turns).

- **Rotor-position averaging over 60 electrical degrees, not one slot pitch.** The dq flux
  linkages and torque ripple with the 6th harmonic (60 deg elec); the instantaneous FEM torque at
  one position differs from 3/2 p (psi_d iq - psi_q id) by 7 % (ipm, id 0, iq 10 A) and 11 % (spm)
  because the dq formula leaves out dW'/dtheta. Over one 60 deg elec span (24 positions) the means
  agree to 0.01-0.03 % (ipm 3.5356 / 3.5351 N m; spm 1.4283 / 1.4286; spm_outer 5.3216 / 5.3229);
  3 equally spaced positions (-20, 0, +20 deg elec) are within 0.4 % of the 24-position mean. One
  slot pitch is 30 deg elec on the 24-slot ipm and 150 deg elec on spm_outer, which does not cancel
  the 6th harmonic, so the span is 60 deg elec (`span_deg_elec`).
- **Map checks** (tolerances fixed in `dqmap` before the first run):

  | model | dq vs FEM torque RMS (2 %) | symmetry in iq, 2 points (2 %) | integrability (5 % of L) | map vs full-period mean at 9 points (2 %) |
  |---|---|---|---|---|
  | ipm (V) | 0.081 % | 0.19 % | 0.0074 % | 0.042 % |
  | spm (age) | 0.43 % | 0.051 % | 0.015 % | 0.048 % |
  | spm_outer | 0.24 % | 0.34 % | 0.0084 % | 0.033 % |

- **Off-grid points.** Five (id, iq) points between grid nodes (fractions (-0.25, 0.45), (-0.6, 0.75),
  (-0.9, 0.3), (-0.1, 0.9), (-0.75, 0.55) of i_max), solved directly with the same 3 positions:
  interpolated psi_d, psi_q (relative to |psi|) and torque agree within 0.003 % (ipm, 12 A) and
  0.001 % (spm, 11 A). Caveat: at these currents the maps are nearly linear; even bilinear
  interpolation is within 0.013 % on the ipm, so this does not exercise strong saturation (the
  spline's error on a hard knee is in `tests/test_performance.py`: 2 % on a 7-point axis).
- **Off-grid points under saturation.** ipm with the map extended to 2.5 x i_max = 30 A (7 x 7,
  154 solves, 141 s): incremental Lq falls from 5.454 mH at the origin to 2.440 mH at (0, 30 A)
  (ratio 0.447) and is 3.314 mH at (-30, 30 A); Ld 2.197 -> 2.104 mH. The same five off-grid
  fractions, tolerance 2 % fixed before the run: worst 0.022 % (psi) and 0.018 % (torque). Map checks
  at 30 A: dq vs FEM 0.27 %, symmetry 0.11 %, integrability 0.071 %. The 7-point spline resolves
  this curvature with a wide margin, so no under-resolution warning was added.

- **Iron loss.** The FEMM 5 materials library carries no loss coefficients (M-19 14 mil: sigma
  1.923 MS/m, lamination 0.3556 mm, fill 0.955, `Phi_h` 0). The core-loss example shipped with FEMM 5,
  `examples/mySPMLossScriptAGB.py` (D. Meeker), uses for its "M-19 Steel" ch = 143 W/(m^3 T^2 Hz),
  ce = 0.530 W/(m^3 T^2 Hz^2), loss per harmonic (ch f + ce f^2) |B_k|^2 summed over both components
  and divided by the stacking factor; this is the preset `m19_femm_example` (cited, not fitted to
  the 14 mil library curve). The classical eddy coefficient from the library data, pi^2 sigma d^2 / 6,
  is 0.40 W/(m^3 T^2 Hz^2), so the example's ce includes ~30 % excess loss. The estimate needs a
  fixed mesh (air-gap element): element B waveforms over one electrical period (36 positions on
  the 24/4 ipm, 24 on spm and spm_outer) at 3 x 3 (id, iq) points.
  Check against a hand estimate (kh f + ke f^2)(B1_tooth^2 V_teeth + B1_yoke^2 V_yoke) / fill, B1 the
  fundamental at the mid-tooth and mid-yoke element, at (id 0, iq i_max) and the base-speed
  frequency, factor 2 stated beforehand (both are estimates of the stator iron loss with the same
  coefficients): ipm 18.02 W vs 14.32 W (ratio 1.26; B1 tooth 1.20 T,
  yoke 1.21 T, 118.9 Hz); spm 8.99 vs 6.13 W (1.47; 1.11 / 0.75 T, 133.5 Hz). The FEM-based value is
  higher as expected (harmonics, tooth tips, non-uniform B).
- **Results at the defaults** (efficiency and losses are ESTIMATES: copper loss from an estimated DC
  resistance, iron loss from the FEMM 5 example coefficients; magnet eddy, PWM, AC copper, stray and mechanical loss neglected):

  | model | i_max / v_dc | R (est.) | base speed | max speed | peak torque | max power | peak efficiency (estimate) | solves / time |
  |---|---|---|---|---|---|---|---|---|
  | ipm (V) | 12 A / 170 V | 0.309 ohm | 3566 rpm | 5152 rpm | 4.434 N m | 1700 W | 96.3 % | 478 / 380 s |
  | spm (age) | 11 A / 72 V | 0.130 ohm | 4005 rpm | 4627 rpm | 1.572 N m | 662 W | 95.8 % | 370 / 93 s |
  | spm_outer | 3 A / 260 V (Studio defaults) | 0.613 ohm | 3979 rpm | 4211 rpm | 1.600 N m | 663 W | 93.8 % | 370 / 236 s |

  spm_outer iron-loss cross-check (e): model 40.4 W vs hand estimate 25 W at 331.6 Hz (ratio 1.62, inside
  the factor 2 stated beforehand; both are estimates; B1 tooth / yoke 1.60 / 0.53 T).
- **Iron-loss sums on a 1/N sector are full-machine values** (element volumes are multiplied by N).
  Measured on the spm benchmark (air-gap element), full machine vs sector: stator hysteresis and eddy
  sums differ by 0.08 % / 0.12 % (sector 2) and 0.23 % / 0.28 % (sector 4) of the stator sum, psi_pm by
  0.007 % / 0.010 %; tolerance 3 %, fixed before the run (tests/live/test_live_efficiency_map.py).

  All three have a finite maximum speed (psi_pm / Ld well above i_max). The verdict is CHECK by
  design: `efficiency_is_an_estimate` is informational and `doubts` lists the neglected losses.
- **Closed forms** (offline, `tests/test_performance.py`): MTPA angle, torque at I_max and base
  speed (R = 0 and R > 0), the field-weakening envelope with Ld = Lq both for psi_m < L I_max
  (torque at every speed, MTPV branch 3/2 p psi_m V / (w L)) and psi_m > L I_max (w_max = V /
  (psi_m - L I_max)), and a salient R > 0 field-weakening point against an independent bisection,
  all within 0.5 %; the spline is exact for these linear maps, the fine-mesh search adds ~1e-5.

## Core reliability: framing, engine lifetime, post-processor reuse (0.3.0; same install, build 06Oct2026)

Measured on Windows 11 with the femm-qt install of the live suite; scripts reproduced by
`tests/live/test_live_core_reliability.py` and `tests/test_ipc_transport.py`.

- **A reply can span several lines.** A value that is a string containing newlines is sent as is:
  `"a"+chr(10)+"b"` -> `a\nb\n`, `"x"+chr(13)+chr(10)+"y"` -> `x\r\ny\n`. `print()` output never
  reaches the socket. The protocol has no length prefix, so the client reads until a received chunk
  ends with `\n`, returns the first line (as before) and discards the rest; a TCP segment boundary
  falling exactly after an embedded newline cannot be detected. FEMM's own getters never return such
  strings. A first line of exactly 65535 bytes plus its newline fills one 65536-byte receive and looks
  complete: `"x"*65535+chr(10)+"y"` followed by `1+1` returned `y` before the fix. FEMM writes a reply
  at once, so a non-blocking read after the newline finds the tail: 600 of 600 tries at 65535, 65534,
  131071 and 196607 bytes (`tests/live/test_live_core_reliability.py`). Cost: one zero-timeout
  `select` per call, about 7 us (`1+1`: median 31.5 -> 38.3 us over 3000 calls; a 200 kB reply within
  the noise); a non-blocking recv with its timeout toggles cost about 30 us and was replaced. A timed wait after a
  single-line reply was rejected because any wait costs a whole Windows timer tick (5 ms asked, about
  15 ms paid on a 200 kB reply).
- **Bulk replies** have no trailing tab; integers (node indices, groups, `0`) print without a decimal
  point. Python's `float()` per token gives the same doubles as the former int/float/complex route
  (`-0` is int 0, i.e. +0.0); the fast path is 5-6x faster (50k-element `mo_getallelements`, 387 086
  values: 361 ms -> 56 ms).
- **Ports.** On this Windows machine a `connect()` to a loopback port nobody listens on is retried, not
  refused: the old connect-based free-port probe waited its full 0.2 s per free port (200 ports in
  41 s, each launch about 0.4 s). A bind test answers in about 30 us. An engine started on a port held
  by a plain socket exits at once with code 1; started on a port where another femm engine listens it
  keeps running (unbound) and a connect reaches the other engine, which answers
  `error:femm-qt is already connected to another client`. A connect made in the instant before the
  engine exits reaches whatever holds the port, which may never answer: the start-up handshake
  (`setcurrentdirectory`) therefore has a 15 s timeout, and while it waits the launcher watches its own
  process, so a connection that reached another listener fails within 0.1 s of that process exiting. A
  launch on a free port takes 0.09 s instead of 0.76 s (median of 5, `launch(port=pick_free_port(49700))`).
- **Parallel launches** (review of 0.3.0): two threads calling `launch(port=None)` both found 48015
  free and both started an engine on it; the loser's handshake was reset (WinError 10053 / 10054, not
  retried) and it killed its own process, which in 2 of 4 trials was the engine the other thread's link
  used. Now launches are serialised in the process (port choice, start, handshake), every auto launch
  (`port=None` or `0`) takes an OS-picked port (48015 stays free for batch runs, which always bind it,
  and for a femm_gui the user opens), any failure before the first answer is retried on a fresh port
  (3 tries), and only the process the launch started is killed: 3 threads x 3 trials each got their own
  live engine.
- **Engine lifetime when the parent dies hard** (TerminateProcess, before this release): an engine with
  no client yet (start-up window) lived on indefinitely (> 120 s); an engine whose client was killed
  during a solve (spm, ~5.5 s solve) was still alive 120 s later; only an idle connected engine exited
  (< 1 s). The solver runs in a child process (`fkn.exe` under `femm_headlessw.exe`). Since 0.3.0 every
  headless engine `launch()` starts is put in a Windows job object with KILL_ON_JOB_CLOSE: in all three
  cases the engine (and its solver child) is gone within 1 s of the parent's death. Engines reached with
  `connect()` / `attach=True` are never put in the job. macOS / Linux (not measured here): no
  equivalent without new dependencies (PR_SET_PDEATHSIG fires when the launching *thread* ends), so an
  engine there can still outlive a hard-killed parent in the start-up window or during a solve; normal
  interpreter exits close it (atexit).
- **mo_close between consecutive solves is not needed and costs memory.** `mi_analyze` +
  `mi_loadsolution` replaces the loaded solution in place: with and without `mo_close` in between the
  replies were identical to the last digit (ipm, 50 current states x 4 queries; round wire, 21 AC/DC
  states with frequency changes; and a battery of 10 experiments incl. rotate-and-remesh cogging, AC
  sweep, age animation: 0 differing numbers). Each `mo_close` + `mi_loadsolution` cycle grew the
  engine's private memory by about 9.3 MB on the ipm template (50 cycles 14.6 -> 481 MB) against
  0.2 MB per solve without it; the experiment battery ended at 334 MB before, 16.5 MB after. Sweeps no
  longer close the post-processor per step (a failed solve still closes it).
- **Batching read-only queries in one request line is not worth it.** A list expression returns the
  Python repr (`[(3.23986876666213,), (-3.0, ...)]`), not tab-separated values (`-3` becomes `-3.0`); a
  tuple sum flattens only partly (`(x,)\t...`); `*` unpacking in a tuple display is refused. One round
  trip costs 0.58 ms against 753 ms for a solve + load on ipm: 8 saved round trips would be 0.6 % of a
  solve. Not done.
- **Journal cap.** `FemmLink.journal_limit` = 5000 lines; later lines are dropped (counted in
  `journal_dropped`) and `femm_export_pyfemm_script` / `femm_journal` now say the export is incomplete.

## Open questions (unverified)

None left from the 0.2.0 audit. Section 9 above lists older items; the ones settled live are marked
there.
