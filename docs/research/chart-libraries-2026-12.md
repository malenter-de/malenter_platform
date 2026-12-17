# Research: charting libraries for the portals (December 2026)

> **Status:** research note of 2026-12-17, from a session with Kyell. It
> asks which charting library fits the portals: static pages built with
> Astro, interactive parts as Svelte 5 islands, the way to a SvelteKit
> application kept open, colours from `arbo_design`, charts readable
> without JavaScript and by keyboard and screen reader. Versions, dates
> and licences were read on 2026-12-17 from the npm registry and each
> project's repository; sizes from bundlephobia; nothing was installed
> or measured here. *(from memory)* marks what was not checked.

## The candidates

| Library | Version, licence | SVG at build time | What it brings | What speaks against it |
|---|---|---|---|---|
| **Layer Cake** | 11.0.0 (2026-09-06), MIT | Yes, responsive without JavaScript (`ssr`, percent ranges); Svelte 5 | The frame of a chart: scales, sizes, layers. The marks are one's own Svelte markup, so CSS custom properties work directly | No marks: every bar and line is written by hand; one maintainer |
| **LayerChart** | 2.17.0 (2026-12-14), MIT | Yes, at a fixed size; Svelte 5 | Marks for nearly everything: treemap with zoom, partition, sankey, annotations | A release a week, one main author, its accessibility work still open |
| **SveltePlot** | 0.14.2 (2026-04-12), ISC | Undocumented | Plot's grammar in Svelte | No release since April, no hierarchy marks |
| **Observable Plot** | 0.6.19 (2026-11-05), ISC | Yes, through JSDOM, at a fixed pixel width | A concise grammar, ARIA labels on marks | No treemap or sankey; no release for 21 months before November; a second chart system beside the Svelte islands |
| **D3 modules** | d3 7.9.2 (2026-11-03), ISC | Pure computation | Layouts and scales (`d3-hierarchy`, `d3-scale`, `d3-shape`, `d3-sankey`), a few kilobytes each | Everything else by hand |
| **Apache ECharts** | 6.1.0 (2026-05-19), Apache-2.0 | Yes, as a string | Treemap with drill-down and sankey built in; `arbo_design` ships its theme | 368 kB, no keyboard access documented, markup one cannot style with CSS |
| **Vega-Lite** | 6.5.0 (2026-10-08), BSD-3 | Yes | A declarative grammar | 280 kB with Vega, no treemap |
| **Unovis** | 1.8.1 (2026-11-10), Apache-2.0 | No | Treemap, sankey | Cannot render without a browser |

Ruled out at once: Chart.js and uPlot draw to a canvas, so nothing
stands in the HTML; Plotly and AG Charts are several hundred kilobytes;
visx is React; Highcharts is commercial; Datawrapper and Flourish host
the charts on their own servers.

## What newsrooms and science communicators use

Where they say so in public: The Pudding relies on D3 and Svelte, its
starter on SvelteKit and Svelte 5; Reuters Graphics builds on a
Svelte-based kit; Datawrapper's own chart core is Svelte; Zeit Online
uses mostly Datawrapper and D3 for special cases (stated in January
2024); Our World in Data has its own tool on React and D3. No current
statement was found for the New York Times or the Financial Times.

## What follows

- **Charts are Svelte 5 components that render SVG, on Layer Cake with
  `d3-scale` and `d3-shape`.** The same component is plain HTML in an
  Astro page and an island where it has to react, moves to SvelteKit
  unchanged, ships no JavaScript for a static chart, and takes its
  colours from `arbo_design`'s custom properties. It is what the teams
  above do. The price is that the marks are written here: bar, diverging
  bar, line, sparkline, direct label.
- **The way down the hierarchy is a component of the portal's own,**
  on `d3-hierarchy`: real buttons, a trail, keyboard access. No library
  looked at offers keyboard access for a zoomable hierarchy.
- **At build time:** every table, time series, ranked and diverging
  bars, small multiples, sparklines. **As an island:** only the way
  down and tooltips.
- **LayerChart is the fallback** if writing marks costs too much.
- **Not ECharts on a public page,** for its size and its missing
  keyboard access; it stays where `arbo_design` uses it, in dashboards.
  **Not Observable Plot as the base,** which
  [budget-data-model-2026-12.md](budget-data-model-2026-12.md) had
  proposed: it would be a second chart system beside the islands.

Sources: the npm registry and the GitHub repository of each package;
[layercake.graphics/guide](https://layercake.graphics/guide);
[ECharts on server rendering](https://echarts.apache.org/handbook/en/how-to/cross-platform/server/)
and [on ARIA](https://echarts.apache.org/handbook/en/best-practices/aria/);
[Astro on framework components](https://docs.astro.build/en/guides/framework-components/);
[pudding.cool/resources](https://pudding.cool/resources);
[Reuters Graphics, tech stack](https://reuters-graphics.github.io/docs_onboarding-guide/graphics_department/tech-stack-overview);
[Datawrapper on Zeit Online](https://www.datawrapper.de/blog/zeit-online-julius-troeger)
and [on its move to SvelteKit](https://www.datawrapper.de/blog/migrating-our-web-app-to-sveltekit).
