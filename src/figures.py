"""Figures for the README (figures/*.png) and the interactive map (docs/index.html)."""
import json

import geopandas as gpd
import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap, Normalize
from matplotlib.lines import Line2D

from common import DERIVED, RESULTS, ROOT, blocks

matplotlib.use("Agg")
FIG = ROOT / "figures"
FIG.mkdir(exist_ok=True)

# dark poster palette
BG, LAND, EDGE, ROAD = "#0b0f14", "#121922", "#1f2a36", "#26313d"
INK, INK2, MUTED = "#ece9e1", "#c3c2b7", "#8a887f"
# one hue (orange) stepped from dim to bright: longer clearance glows brighter
HOURS = LinearSegmentedColormap.from_list("hours", ["#4a2410", "#8c3b14", "#d95926", "#f59a5c", "#ffd9b8", "#fff4ea"])
# categorical slots 1-3 (dark mode), validated all-pairs
LOC = {"exit": "#3987e5", "inside": "#d95926", "downstream": "#199e70"}
LOC_LABEL = {"exit": "on the town line (what ratios count)", "inside": "inside town", "downstream": "past the town line"}

plt.rcParams.update({"font.family": ["Segoe UI", "DejaVu Sans"], "text.color": INK, "axes.labelcolor": INK2,
                     "xtick.color": MUTED, "ytick.color": MUTED, "axes.edgecolor": EDGE,
                     "figure.facecolor": BG, "axes.facecolor": BG, "savefig.facecolor": BG})


def towns():
    t = pd.read_csv(RESULTS / "towns.csv", dtype={"geoid": str}).set_index("geoid")
    return t[t.mainland]


def state():
    s = gpd.read_file(f"zip://{ROOT / 'data/raw/cb_2020_us_state_500k.zip'}")
    return s[s.STUSPS == "CA"].to_crs(3310)


def counties():
    c = gpd.read_file(f"zip://{ROOT / 'data/raw/cb_2020_us_county_500k.zip'}")
    return c[c.STATEFP == "06"].to_crs(3310)


def glow(ax, x, y, s, c, **kw):
    for k, a in ((7, 0.05), (3, 0.14), (1.6, 0.35)):
        ax.scatter(x, y, s=s * k, c=c, alpha=a, linewidths=0, **kw)
    ax.scatter(x, y, s=s, c=c, linewidths=0, **kw)


def label_without_overlap(fig, ax, rows, text, offsets=((9, 4), (9, -11), (-9, 4), (-9, -11))):
    """Greedy labels: try a few offsets, skip a label that would overlap one already placed."""
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    placed = []
    for _, r in rows.iterrows():
        for dx, dy in offsets:
            a = ax.annotate(text(r), (r.x, r.y), xytext=(dx, dy), textcoords="offset points", fontsize=8.2,
                            color=INK2, zorder=6, ha="left" if dx > 0 else "right")
            bb = a.get_window_extent(renderer).expanded(1.05, 1.15)
            if not any(bb.overlaps(q) for q in placed):
                placed.append(bb)
                break
            a.remove()


def hero(t):
    fig, ax = plt.subplots(figsize=(10, 12.4))
    ax.set_axis_off()
    state().plot(ax=ax, color=LAND, edgecolor=EDGE, linewidth=0.8)
    counties().boundary.plot(ax=ax, color="#18212b", linewidth=0.4)
    roads = gpd.read_file(DERIVED / "ca_major_roads.gpkg")
    for hw, lw, col in (("primary", 0.25, "#1e2833"), ("trunk", 0.4, ROAD), ("motorway", 0.55, "#2f3b48")):
        roads[roads.highway == hw].plot(ax=ax, color=col, linewidth=lw)

    t = t.sort_values("clearance90_min")
    hours = t.clearance90_min / 60
    norm = Normalize(0, 2)
    size = 5 + 0.0028 * t["pop"]
    glow(ax, t.x, t.y, size, HOURS(norm(hours.clip(upper=2))), zorder=4)
    cut = t[t.n1_stranded_share > 0.05]
    ax.scatter(cut.x, cut.y, s=(5 + 0.0028 * cut["pop"]) * 5, facecolors="none", edgecolors=INK,
               linewidths=0.7, alpha=0.85, zorder=5)
    label_without_overlap(fig, ax, t.nlargest(14, "clearance90_min"),
                          lambda r: f"{r['name']}  {r.clearance90_min / 60:.1f} h")

    xmin, ymin, xmax, ymax = state().total_bounds
    ax.set_xlim(xmin - 40_000, xmax + 20_000)
    ax.set_ylim(ymin - 20_000, ymax + 30_000)
    fig.text(0.06, 0.955, "Exit Time", fontsize=30, weight="bold", color=INK)
    fig.text(0.06, 0.928, f"Hours until 90% of households have driven out of {len(t)} wildfire-exposed California towns,",
             fontsize=11.5, color=INK2)
    fig.text(0.06, 0.910, "if everyone leaves at once and every road is open. Ringed towns lose more than 5% of their",
             fontsize=11.5, color=INK2)
    fig.text(0.06, 0.892, "vehicles' only way out when a single exit road closes.", fontsize=11.5, color=INK2)

    cax = fig.add_axes([0.08, 0.20, 0.25, 0.012])
    cb = fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=HOURS), cax=cax, orientation="horizontal")
    cb.set_ticks([0, 0.5, 1, 1.5, 2])
    cb.set_ticklabels(["0", "30 min", "1 h", "1.5 h", "2 h+"])
    cb.outline.set_visible(False)
    cax.tick_params(colors=INK2, labelsize=9, length=0)
    cax.set_title("time until 90% are out, all roads open", fontsize=9.5, color=INK2, loc="left")

    ins = fig.add_axes([0.08, 0.06, 0.30, 0.10])
    for col, lab, c in (("clearance90_min", "all roads open", "#f59a5c"), ("n1_clearance90_min", "worst single exit closed", INK)):
        v = np.sort(t[col].dropna() / 60)
        ins.plot(v, 1 - np.arange(len(v)) / len(v), color=c, lw=2, label=lab)
    ins.set_xlim(0, 3)
    ins.set_ylim(0, 1)
    ins.set_xlabel("hours until 90% are out", fontsize=8.5)
    ins.set_ylabel("share of towns slower", fontsize=8.5)
    ins.tick_params(labelsize=8)
    ins.spines[["top", "right"]].set_visible(False)
    ins.legend(frameon=False, fontsize=8, labelcolor=INK2, loc="upper right")

    fig.text(0.06, 0.02, "Flow-over-time model on OpenStreetMap roads; 2020 Census occupied homes x 1.5 vehicles; "
             "towns = Census places in the top 10% nationally for wildfire risk to homes (USFS 2026), 500-50,000 people.",
             fontsize=7.2, color=MUTED)
    fig.savefig(FIG / "hero_map.png", dpi=200)
    plt.close(fig)


def ratio_vs_flow(t, summary):
    fig, ax = plt.subplots(figsize=(9, 6.6))
    has = t.bottleneck_exit_share.notna()
    where = t[["bottleneck_exit_share", "bottleneck_inside_share", "bottleneck_downstream_share"]].idxmax(axis=1)
    where = where.str.replace("bottleneck_", "").str.replace("_share", "")
    for k, c in LOC.items():
        s = t[has & (where == k)]
        ax.scatter(s.people_per_major_exit_lane, s.clearance90_min / 60, s=22, c=c, alpha=0.85, linewidths=0.4,
                   edgecolors=BG, label=f"main bottleneck {LOC_LABEL[k]}")
    ax.set_xscale("log")
    ax.set_yscale("log")
    from matplotlib.ticker import FixedLocator, FuncFormatter, NullLocator
    ax.xaxis.set_major_locator(FixedLocator([30, 100, 300, 1000, 3000]))
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:,.0f}"))
    ax.yaxis.set_major_locator(FixedLocator([0.1, 0.25, 0.5, 1, 2, 3]))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v * 60:.0f} min" if v < 1 else f"{v:g} h"))
    for a in (ax.xaxis, ax.yaxis):
        a.set_minor_locator(NullLocator())
    ax.set_xlabel("people per public exit lane at the town line (the ratio used in public rankings)")
    ax.set_ylabel("time until 90% are out, flow model")
    ax.grid(color="#1b232c", lw=0.6)
    ax.spines[["top", "right"]].set_visible(False)
    flow_top = set(t.clearance90_min.nlargest(30).index)
    ratio_top = set(t.people_per_major_exit_lane.nlargest(30).index)
    miss = t.loc[sorted(flow_top - ratio_top)].nlargest(8, "clearance90_min")
    for g, r in miss.iterrows():
        ax.scatter(r.people_per_major_exit_lane, r.clearance90_min / 60, s=70, facecolors="none",
                   edgecolors=INK, linewidths=0.8, zorder=4)
    pts = miss.assign(x=miss.people_per_major_exit_lane, y=miss.clearance90_min / 60)
    label_without_overlap(fig, ax, pts, lambda r: r["name"], offsets=((7, 4), (7, -10), (-7, 4), (-7, -10), (7, 12)))
    h = summary["t90"]["H1"]
    rho, top = h["spearman_major_lane_ratio"], h["top30_overlap_major_lane_ratio"] * 30
    head = "Exit ratios and flow disagree" if h["supported"] else "Exit ratios track flow"
    ax.set_title(f"{head}: Spearman {rho:.2f}; {top:.0f} of the 30 slowest towns are in the ratio's worst 30",
                 fontsize=11, color=INK, loc="left")
    ax.scatter([], [], s=70, facecolors="none", edgecolors=INK, linewidths=0.8,
               label="among the 30 slowest by flow, missed by the ratio's worst 30")
    ax.legend(frameon=False, fontsize=8.5, labelcolor=INK2, loc="lower right")
    fig.tight_layout()
    fig.savefig(FIG / "ratio_vs_flow.png", dpi=200)
    plt.close(fig)


def bottleneck_barcode(t, summary):
    tot = t.bottleneck_exit_share + t.bottleneck_inside_share + t.bottleneck_downstream_share
    s = t[tot > 0.5].sort_values("clearance90_min", ascending=False)
    fig, (ax, ax2) = plt.subplots(2, 1, figsize=(11, 4.8), height_ratios=[3, 1.1], sharex=True)
    x = np.arange(len(s))
    bottom = np.zeros(len(s))
    for k in ("exit", "inside", "downstream"):
        v = s[f"bottleneck_{k}_share"].to_numpy()
        ax.bar(x, v, bottom=bottom, width=1.0, color=LOC[k], linewidth=0, label=LOC_LABEL[k])
        bottom += v
    ax.set_ylim(0, 1)
    ax.set_yticks([0, 0.5, 1])
    ax.set_yticklabels(["0", "50%", "100%"])
    ax.set_ylabel("share of binding\nroad capacity")
    ax.spines[["top", "right", "bottom"]].set_visible(False)
    ax.legend(frameon=False, ncol=3, fontsize=9, labelcolor=INK2, loc="upper center", bbox_to_anchor=(0.5, 1.2))
    ax2.bar(x, s.clearance90_min / 60, width=1.0, color="#f59a5c", linewidth=0)
    ax2.set_ylabel("hours to\n90% out")
    ax2.set_xlabel("towns, slowest to fastest")
    ax2.set_xticks([])
    ax2.spines[["top", "right"]].set_visible(False)
    share = summary["H2"]["share_towns_exit_minority"] * 100
    fig.suptitle(f"Where the jam forms: in {share:.0f}% of towns most of the binding capacity is not on "
                 "the exit roads a ratio counts", x=0.01, ha="left", fontsize=11.5, color=INK)
    fig.tight_layout()
    fig.savefig(FIG / "bottleneck_location.png", dpi=200)
    plt.close(fig)


def fragility(t, n=25):
    whole = t[t.n1_stranded_share >= 0.999]                    # one closure cuts off every home
    rest = t.drop(whole.index).assign(key=lambda d: d.n1_clearance90_min.fillna(d.clearance90_min))
    s = pd.concat([rest.nlargest(n, "key").iloc[::-1], whole.assign(key=whole.clearance90_min)])
    fig, ax = plt.subplots(figsize=(9, 8.6))
    y = np.arange(len(s))
    part = s.index.isin(rest.index)
    ax.hlines(y[part], s.clearance90_min[part] / 60, s.key[part] / 60, color="#3a4552", lw=2)
    ax.scatter(s.clearance90_min / 60, y, s=36, color="#8c3b14", zorder=3, label="all roads open")
    ax.scatter(s.key[part] / 60, y[part], s=36, color="#ffd9b8", zorder=3, label="worst single exit closed")
    ax.scatter(s.clearance90_min[~part] / 60 + 0.12, y[~part], s=50, marker="x", color=INK, zorder=3,
               label="one closure cuts off every home")
    for yi, (g, r) in zip(y, s.iterrows()):
        if r.n1_stranded_share >= 0.999:
            tag = "  every home cut off by one closure"
        elif r.n1_stranded_share > 0.005:
            tag = f"  {r.n1_stranded_share * 100:.0f}% of vehicles cut off"
        else:
            tag = ""
        ax.text(max(r.key, r.clearance90_min) / 60 + (0.2 if r.n1_stranded_share >= 0.999 else 0.05), yi, tag,
                va="center", fontsize=7.8, color=INK2)
    ax.axhline(len(s) - len(whole) - 0.5, color=EDGE, lw=0.8)
    ax.set_yticks(y)
    ax.set_yticklabels(s["name"], fontsize=8.6, color=INK2)
    ax.set_xlabel("hours until 90% are out")
    ax.grid(axis="x", color="#1b232c", lw=0.6)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.tick_params(axis="y", length=0)
    ax.legend(frameon=False, fontsize=9, labelcolor=INK2, loc="lower right")
    ax.set_title(f"The {n} slowest towns when one exit road is blocked at the town line", fontsize=12,
                 color=INK, loc="left")
    fig.tight_layout()
    fig.savefig(FIG / "single_closure.png", dpi=200)
    plt.close(fig)


def atlas(t, picks):
    roads = gpd.read_file(DERIVED / "ca_town_roads.gpkg")
    roads["osm_id"] = roads.osm_id.astype("int64")
    base = [json.loads(l) for l in (RESULTS / "raw" / "base.jsonl").read_text(encoding="utf-8").splitlines()]
    hot = {r["geoid"]: set(r.get("bottleneck_osm", [])) for r in base if r["scenario"] == "base"}
    closed = {r["geoid"]: r["closed"] for r in base if r["scenario"].startswith("close")}
    from common import places
    p = places().set_index("GEOID")
    b = blocks()
    fig, axes = plt.subplots(2, 3, figsize=(15, 10.4))
    width = {"motorway": 1.6, "trunk": 1.3, "primary": 1.1, "secondary": 0.9, "tertiary": 0.8}
    for ax, g in zip(axes.flat, picks):
        poly = p.loc[g].geometry
        r = t.loc[g]
        minx, miny, maxx, maxy = poly.buffer(1500).bounds
        cx, cy, half = (minx + maxx) / 2, (miny + maxy) / 2, max(maxx - minx, maxy - miny) / 2
        minx, maxx, miny, maxy = cx - half, cx + half, cy - half, cy + half     # square panels
        rr = roads.cx[minx:maxx, miny:maxy]
        lw = rr.highway.map(width).fillna(0.45)
        rr.plot(ax=ax, color="#33404e", linewidth=lw)
        bb = b[(b.x > minx) & (b.x < maxx) & (b.y > miny) & (b.y < maxy) & (b.occupied > 0)]
        ax.scatter(bb.x, bb.y, s=bb.occupied * 0.25, color="#8a887f", alpha=0.25, linewidths=0)
        gpd.GeoSeries([poly]).boundary.plot(ax=ax, color=INK2, linewidth=0.8, linestyle=(0, (4, 3)))
        h = rr[rr.osm_id.isin(hot.get(g, set()))]
        for k, a in ((9, 0.08), (4, 0.25)):
            h.plot(ax=ax, color="#f59a5c", linewidth=k, alpha=a)
        h.plot(ax=ax, color="#ffd9b8", linewidth=1.6)
        ax.set_xlim(minx, maxx)
        ax.set_ylim(miny, maxy)
        ax.set_aspect("equal")
        ax.set_axis_off()
        line2 = (f"one exit closed: {r.n1_stranded_share * 100:.0f}% cut off" if r.n1_stranded_share > 0.005
                 else f"one exit closed: {r.n1_clearance90_min / 60:.1f} h")
        ax.set_title(f"{r['name']}\n{r['pop']:,.0f} people · 90% out in {r.clearance90_min / 60:.1f} h · {line2}",
                     fontsize=10, color=INK, loc="left")
    fig.legend(handles=[Line2D([], [], color="#ffd9b8", lw=2.2, label="roads that set the clearance time (min cut)"),
                        Line2D([], [], color=INK2, lw=0.8, ls=(0, (4, 3)), label="town line"),
                        Line2D([], [], marker="o", color="#8a887f", lw=0, alpha=0.6, label="homes (Census blocks)")],
               loc="lower center", ncol=3, frameon=False, fontsize=9.5, labelcolor=INK2)
    fig.tight_layout(rect=(0, 0.04, 1, 0.98))
    fig.savefig(FIG / "town_atlas.png", dpi=180)
    plt.close(fig)


def validation():
    v = pd.read_csv(RESULTS / "validation.csv")
    pub = v.published_90.where(v.published_90.notna(), v.published_100) / 60
    ours = v.clearance90_min.where(v.published_90.notna(), v.clearance_min) / 60
    what = np.where(v.published_90.notna(), "90% out", "all out")
    fig, ax = plt.subplots(figsize=(9, 4.2))
    y = np.arange(len(v))[::-1]
    ax.barh(y + 0.18, pub, height=0.34, color="#3a4552", label="published study")
    ax.barh(y - 0.18, ours, height=0.34, color="#f59a5c", label="this model, everyone leaves at once")
    ax.set_yticks(y)
    ax.set_yticklabels([f"{c.split(' ', 1)[1]} ({w})" for c, w in zip(v.case, what)], fontsize=9, color=INK2)
    ax.set_xlabel("hours")
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.tick_params(axis="y", length=0)
    ax.legend(frameon=False, fontsize=8.5, labelcolor=INK2, loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=2)
    ax.set_title("Known answers: within 8% of the one study where everyone leaves at once,\n"
                 "and shorter than the studies that add slow departures", fontsize=11, color=INK, loc="left")
    fig.tight_layout()
    fig.savefig(FIG / "validation.png", dpi=200)
    plt.close(fig)


def interactive(t):
    import folium
    from pyproj import Transformer
    # no tile service: draw the state, counties and freeways ourselves so the page needs no API key
    m = folium.Map(location=[37.3, -119.5], zoom_start=6, tiles=None, prefer_canvas=True)
    m.get_root().header.add_child(folium.Element(
        f"<style>.leaflet-container{{background:{BG} !important;}} html,body{{background:{BG};}} .leaflet-popup-content{{font-family:Segoe UI,sans-serif}}</style>"))
    st = state().simplify(300).to_crs(4326)
    folium.GeoJson(st.__geo_interface__, style_function=lambda f: {"fillColor": LAND, "color": EDGE, "weight": 1,
                                                                    "fillOpacity": 1}).add_to(m)
    co = counties().simplify(300).boundary.to_crs(4326)
    folium.GeoJson(co.__geo_interface__, style_function=lambda f: {"color": "#1d2731", "weight": 0.6}).add_to(m)
    fw = gpd.read_file(DERIVED / "ca_major_roads.gpkg")
    fw = fw[fw.highway == "motorway"].dissolve().simplify(200).to_crs(4326)
    folium.GeoJson(fw.__geo_interface__, style_function=lambda f: {"color": "#2f3b48", "weight": 1}).add_to(m)
    norm = Normalize(0, 2)
    order = t.sort_values("clearance90_min")
    lon, lat = Transformer.from_crs(3310, 4326, always_xy=True).transform(order.x.to_numpy(), order.y.to_numpy())
    for (g, r), lo, la in zip(order.iterrows(), lon, lat):
        c = matplotlib.colors.to_hex(HOURS(norm(min(r.clearance90_min / 60, 2))))
        n1 = ("homes cut off: " + f"{r.n1_stranded_share * 100:.0f}% of vehicles" if r.n1_stranded_vehicles > 0
              else f"worst single exit closed: {r.n1_clearance90_min / 60:.1f} h to 90% out")
        html = (f"<b>{r['name']}</b><br>{r['pop']:,.0f} people, {r.vehicles:,.0f} vehicles<br>"
                f"90% out: <b>{r.clearance90_min / 60:.1f} h</b>, everyone out: {r.clearance_min / 60:.1f} h<br>{n1}<br>"
                f"public exit roads: {r.exit_roads_major:.0f}, people per exit lane: {r.people_per_major_exit_lane:,.0f}")
        folium.CircleMarker([la, lo], radius=2 + (r["pop"] ** 0.5) / 30, color=c, fill=True, fill_color=c,
                            fill_opacity=0.85, weight=2 if r.n1_stranded_share > 0.05 else 0,
                            popup=folium.Popup(html, max_width=280), tooltip=r["name"]).add_to(m)
    docs = ROOT / "docs"
    docs.mkdir(exist_ok=True)
    m.save(str(docs / "index.html"))


def main(only=None):
    t = towns()
    summary = json.loads((RESULTS / "summary.json").read_text(encoding="utf-8"))
    picks = json.loads((RESULTS / "atlas_picks.json").read_text(encoding="utf-8"))
    jobs = {"hero": lambda: hero(t), "ratio": lambda: ratio_vs_flow(t, summary),
            "bottleneck": lambda: bottleneck_barcode(t, summary), "closure": lambda: fragility(t),
            "validation": validation, "atlas": lambda: atlas(t, picks), "map": lambda: interactive(t)}
    for name, job in jobs.items():
        if not only or name in only:
            job()


if __name__ == "__main__":
    import sys
    main(sys.argv[1:])
