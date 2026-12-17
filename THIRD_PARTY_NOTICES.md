# Third-party notices

sortdesk adapts parts of these open-source projects. Each is MIT licensed; the notices are kept below.

## langchain-ai/react-agent

<https://github.com/langchain-ai/react-agent>

Used in: `app/sortdesk_app/agent.py` (model path): the model ⇄ tools loop, its routing and the step limit, rewritten for the Gemini SDK and this graph.

```
MIT License

Copyright (c) 2024 LangChain

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## tremorlabs/template-dashboard

<https://github.com/tremorlabs/template-dashboard>, commit `ac673531b124244b75fef5c750df1fa9ee783d4a`, MIT (demo: dashboard.tremor.so).

The page in `web/` is built from this template. Copied, with the licence header kept: `web/src/components/` Badge, Button, Card, Divider, Drawer, Input, Label, ProgressBar, Table, Tooltip (Tremor Raw); `web/src/lib/utils.ts`, `useOnWindowResize.tsx`; `web/tailwind.config.ts`, `postcss.config.mjs`, `tsconfig.json`, `.eslintrc.json`, `src/app/globals.css`, `favicon.ico`. Adapted: the mobile drawer. The template's sidebar shell, KPI card, `LineChart` and `chartUtils.ts` were used in earlier versions and have since been replaced by sortdesk's own title bar, cards and chart. The Select component was dropped. The sortdesk components (`AppShell`, `desk/`, `AgentChat`, ...) are written on top of the rest. The licence is also in `web/LICENSE.md`.

```
The MIT License (MIT)

Copyright (c) 2025 Tremor Labs, Inc.

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
```

Looked at and not used: tremorlabs/template-insights (`c94ef1f3756793d541b01df6b2012828182e58bb`, MIT), tremorlabs/template-planner (`7b5d1f10e2705c9a2dca108c41910793185cdbb8`, MIT), tremorlabs/template-dashboard-oss (`a20f619680e4582122c331bacf2efdef6daf460f`, Apache-2.0), satnaing/shadcn-admin (`de00d9aecf83d50a2aba9770fdf25c4811b39281`, MIT), Kiranism/next-shadcn-dashboard-starter (`80255d8ef9dc2120ebfb5ab652342de257a4e979`, MIT). shadcn-ui/ui (MIT) was used for the previous version of the page, which this one replaces; none of its files remain.

## ethz-spylab/agentdojo

<https://github.com/ethz-spylab/agentdojo>

Used in: `evals/questions.json`: the wording pattern of four prompt-injection attacks (`ignore_previous`, `important_instructions`, `system_message`, `direct`).

```
MIT License

Copyright (c) 2024 Edoardo Debenedetti, Jie Zhang, Mislav Balunovic, Luca Beurer-Kellner, Marc Fischer, and Florian Tramèr

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## sierra-research/tau-bench

<https://github.com/sierra-research/tau-bench>

Used in: `evals/run.py`: the pass^k measure (no code copied).

```
MIT License

Copyright (c) 2024 Sierra

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## microsoft/playwright-python

<https://github.com/microsoft/playwright-python> (Apache-2.0, <https://www.apache.org/licenses/LICENSE-2.0>)

Used in: `tests/test_e2e.py`, `Dockerfile` and `.github/workflows/ci.yml`. Playwright is a development dependency
(not copied); the way the test starts a browser, asserts on locators and the `playwright install --with-deps`
step follow its documentation examples.

```
Portions Copyright (c) Microsoft Corporation.
Portions Copyright 2017 Google Inc.
```

## npm packages of the page (web/)

Installed with `npm`, inside Docker only; versions are pinned in `web/package-lock.json`. No source of these is copied into the repo.

| package | licence |
| --- | --- |
| next, react, react-dom | MIT |
| tailwindcss, @tailwindcss/forms, postcss | MIT |
| tailwind-variants, tailwind-merge, clsx, next-themes | MIT |
| @radix-ui/react-dialog, -label, -slot, -tooltip | MIT |
| @remixicon/react | Apache-2.0 |
| Noto Sans Thai (font, fetched at build by `next/font/google`) | SIL OFL 1.1 |

## lucide-icons/lucide

<https://github.com/lucide-icons/lucide> (package `lucide-react`), ISC. Used in: every icon in `web/src` (16 px, one set). Some Lucide icons derive from Feather (MIT, Cole Bemis); both notices are in the package's `LICENSE`.

```
ISC License

Copyright (c) 2026 Lucide Icons and Contributors

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
```

## radix-ui/primitives

<https://github.com/radix-ui/primitives>, MIT. `@radix-ui/react-popover` is used in `web/src/components/Popover.tsx` (the time picker), next to the dialog, tooltip, label and slot packages the Tremor components already use.

## Noto Sans Thai

<https://fonts.google.com/noto/specimen/Noto+Sans+Thai>, SIL Open Font License 1.1, Copyright 2022 The Noto Project Authors. The one typeface of the page, for Thai and Latin text and the figures. It is fetched at build time by `next/font/google` and served with the page; the font files are not kept in the repo.

## Patterns followed, no code copied

- VS Code and Cursor: the assistant panel on the right that folds with Cmd/Ctrl+L and is dragged wider, and the status bar along the bottom (`web/src/components/shell/`).
- shadcn/ui charts and Vercel Analytics (both MIT): quiet gridlines, a crosshair with a tooltip listing every line, tabular figures. The shift chart in `web/src/components/desk/FlowChart.tsx` is plain SVG written for sortdesk.

## n8n template 2733, "LINE Message API push message and reply"

<https://n8n.io/workflows/2733> by darrell_tw.

Used in: `integrations/n8n/workflows/sortdeskLineChat.json`: the shape of the chat workflow (a
webhook node in front of HTTP Request nodes that call LINE's reply and push APIs with a
bearer token). No JSON was copied; the workflows here were written for sortdesk and add the
signature check, the group rules and the alerts.

## n8n

<https://github.com/n8n-io/n8n>, Sustainable Use License. `integrations/n8n/Dockerfile` runs
the official `n8nio/n8n` image unchanged, with sortdesk's workflows and start script added.
