# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["matplotlib==3.10.8"]
# ///
"""Run uv run experiments/plot_results.py after experiments/reconstruct.py."""
import argparse
import csv
from pathlib import Path

import matplotlib as mpl
mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
OUT = ROOT / "experiment-results" / "figures"
INK, BLUE, RED, GOLD = "#172E42", "#216594", "#A63B24", "#F4CA75"
mpl.rcParams.update({"font.size":8.5,"text.color":INK,"axes.labelcolor":INK,
    "axes.spines.top":False,"axes.spines.right":False,"axes.edgecolor":"#8999A5",
    "axes.axisbelow":True,"legend.frameon":False,"pdf.fonttype":42,"hatch.linewidth":.6})


def read(name):
    with (ROOT/"experiment-results"/"analysis"/name).open(encoding="utf-8") as file:
        return list(csv.DictReader(file))


def load(mode,name):
    runs = [r for r in read("summary.csv") if r["run_name"].startswith(mode+"-")]
    if name:
        runs = [r for r in runs if r["run_name"]==name]
    if not runs:
        raise SystemExit(f"Run {mode} is missing")
    run = max(runs,key=lambda r:r["run_name"])
    print(mode,run["run_name"])
    if run["check"]!="consistent":
        raise SystemExit(run["notes"])
    rows = [r for r in read("timeline.csv") if r["run_name"]==run["run_name"] and r["selected"]=="1"]
    rate = [r for r in rows if r["occupancy"]]
    origin = int(rate[0]["time_ns"])
    attempts = {}
    for r in rows:
        r["t"] = (int(r["time_ns"])-origin)/1e6
        if r["attempt"]:
            attempts.setdefault(r["attempt"],{})[r["event"]] = r
    if attempts["1"]["return"]["status"]!="DeadlineExceeded":
        raise SystemExit("The figure requires a T1 timeout.")
    if not all("release" in a for a in attempts.values()) or len(attempts)!=(2 if mode=="on" else 1):
        raise SystemExit("Select runs with one OFF admission and two completed ON admissions.")
    return rate,attempts


def canvas(title,height,panels=1):
    fig,axes = plt.subplots(panels,1,figsize=(7.1,height),squeeze=False,sharex=True)
    fig.subplots_adjust(left=.145,right=.965,bottom=.49/height,top=1-.76/height,hspace=.28)
    fig.text(.035,1-.22/height,title,weight="bold",fontsize=11)
    for ax in axes.flat:
        ax.grid(axis="x",color="#DFE5E9",lw=.65)
        ax.tick_params(length=2)
    return fig,axes[:,0]


def save(fig,name,handles):
    fig.legend(handles=handles,loc="upper left",bbox_to_anchor=(.022,1-.29/fig.get_figheight()),
               ncol=len(handles),columnspacing=1.6,fontsize=8)
    for ext in ("pdf","svg","png"):
        fig.savefig(OUT/f"{name}.{ext}",dpi=300)
    plt.close(fig)


def segments(attempt):
    start = attempt["admission"]["t"]
    end = attempt["release"]["t"]
    cut = min(end,max(start,attempt["return"]["t"]))
    return start,cut,end


def timeline(data,limit):
    fig,(ax,) = canvas("Rate attempt timeline under synthetic delay",2.8)
    for i,(_,attempts) in enumerate(data):
        for key,a in attempts.items():
            y = 2-i-(int(key)-1)
            arrival = a["arrival"]["t"]
            start,cut,end = segments(a)
            if key=="2":
                cut=end
            ax.barh(y,start-arrival,left=arrival,height=.54,color=GOLD,hatch="...",edgecolor=INK,lw=0)
            ax.barh(y,cut-start,left=start,height=.54,color=BLUE)
            ax.barh(y,end-cut,left=cut,height=.54,color=RED,hatch="///",edgecolor="white",lw=0)
            if key=="1":
                ax.text(cut-8,y,f"Timeout at {cut:.1f} ms",color="white",ha="right",va="center")
            else:
                ax.text(arrival-8,y,f"Wait {start-arrival:.2f} ms",ha="right",va="center")
    ax.set(yticks=[2,1,0],yticklabels=["OFF · T1","ON · T1","ON · T2"],xlim=(0,limit),
           xlabel="Time from first Rate arrival (ms)",ylim=(-.55,2.55))
    save(fig,"fig01_attempt_timeline",[Patch(color=BLUE,label="Holding slot"),
         Patch(facecolor=RED,hatch="///",edgecolor="white",label="Holding after Search timeout"),
         Patch(facecolor=GOLD,hatch="...",label="Waiting for admission")])


def steps(data,limit,validation):
    title = "Slot occupancy at Rate transitions" if validation else "Concurrent demand and slot occupancy at Rate"
    fig,axes = canvas(title,3.6,2)
    for ax,(rate,attempts),mode in zip(axes,data,["OFF","ON"]):
        x = [r["t"] for r in rate]
        def values(field):
            return [int(r[field]) for r in rate]
        if validation:
            direct,replay = values("occupancy"),values("reconstructed")
            errors = [abs(a-b) for a,b in zip(direct,replay)]
            area = sum(e*(b-a) for e,a,b in zip(errors,x,x[1:]))
            print(mode,"MAE",sum(errors)/len(errors),"max",max(errors),"absolute area (ms)",area)
            ax.step(x,direct,where="post",color=BLUE,lw=3,marker="o",ms=4,label="Direct sample (step interpolation)")
            ax.step(x,replay,where="post",color=INK,lw=1.3,ls="--",label="Reconstructed from transitions")
            ax.text(.44,.45,f"{errors.count(0)}/{len(errors)} events agree",transform=ax.transAxes,ha="center")
            ax.set(yticks=[0,1],ylim=(-.18,1.22))
        else:
            for field,color,style,width,label in [
                ("present",BLUE,"-",3.6,"Present  N(t)"),
                ("reconstructed",INK,"--",1.6,"Holding slot  O(t)"),
                ("waiting",RED,":",1.8,"Waiting  Q(t)")]:
                ax.step(x,values(field),where="post",color=color,ls=style,lw=width,label=label)
            if mode=="ON":
                a = max(attempts["2"]["arrival"]["t"],attempts["1"]["admission"]["t"])
                b = min(attempts["1"]["release"]["t"],attempts["2"]["admission"]["t"])
                if b>a:
                    ax.axvspan(a,b,color=GOLD,alpha=.28)
                    ax.text((a+b)/2,1.5,f"{b-a:.2f} ms",ha="center",va="center",fontsize=8)
            ax.set(yticks=[0,1,2],ylim=(-.2,2.3))
        ax.set_ylabel(mode,rotation=0,labelpad=20,va="center",weight="bold")
        ax.set_xlim(-limit*.01,limit)
    axes[-1].set_xlabel("Time from first Rate arrival (ms)")
    save(fig,"fig02_occupancy_validation" if validation else "fig03_concurrent_demand",
         axes[0].get_legend_handles_labels()[0])


def breakdown(data):
    fig,(ax,) = canvas("Cumulative slot time under synthetic delay",2.45)
    colors = [BLUE,RED,GOLD]
    for y,(_,attempts) in zip([1,0],data):
        start,cut,end = segments(attempts["1"])
        retry = attempts.get("2")
        extra = retry["release"]["t"]-retry["admission"]["t"] if retry else 0
        left = 0
        for i,value in enumerate([cut-start,end-cut,extra]):
            ax.barh(y,value,left=left,height=.48,color=colors[i],hatch=["","///",".."][i],
                    edgecolor="white" if i<2 else INK,lw=0)
            if value>70:
                ax.text(left+value/2,y,f"{value:.2f}",color="white" if i<2 else INK,
                        ha="center",va="center",bbox=dict(facecolor=colors[i],edgecolor="none",pad=1))
            left+=value
        ax.text(left+9,y,f"{left:.2f} ms",va="center",weight="bold")
        if extra:
            ax.annotate(f"T2  {extra:.2f} ms",(left-extra/2,y-.24),xytext=(-12,-12),
                        textcoords="offset points",ha="right",arrowprops=dict(arrowstyle="-",lw=.7))
    ax.set(xlim=(0,ax.dataLim.xmax*1.21),ylim=(-.96,1.5),yticks=[1,0],yticklabels=["OFF","ON"],
           xlabel="Time holding the slot (ms)")
    save(fig,"fig04_occupancy_breakdown",[Patch(color=BLUE,label="T1 before timeout"),
         Patch(facecolor=RED,hatch="///",edgecolor="white",label="T1 after timeout"),
         Patch(facecolor=GOLD,hatch="..",label="T2")])


def load_batch(mode, name):
    batches = [row for row in read("batch_summary.csv") if row["mode"] == mode]
    if name:
        batches = [row for row in batches if row["run_name"] == name]
    if not batches:
        raise SystemExit(f"No {mode.upper()} batch is available.")
    batch = max(batches, key=lambda row: row["run_name"])
    print(mode.upper(), batch["run_name"], f"({batch['requests']} requests)")

    timeline = read("timeline.csv")
    rows = [row for row in timeline
            if row["run_name"].startswith(batch["run_name"] + "/") and row["selected"] == "1"]
    rate = [row for row in rows if row["event"] in ("arrival", "admission", "release", "canceled")]
    if not rate:
        raise SystemExit(f"No Rate events found in {batch['run_name']}.")
    origin = min(int(row["time_ns"]) for row in rate)
    for row in rows:
        row["t"] = (int(row["time_ns"]) - origin) / 1e6
    rate.sort(key=lambda row: int(row["time_ns"]))
    return batch, rows, rate


def batch_timeline(data):
    total_rows = sum(len([row for row in rows if row["event"] == "arrival"]) for _, rows, _ in data)
    height = max(5.0, 0.22 * total_rows + 1.8)
    fig, (ax,) = canvas("Concurrent Rate attempts in 20-request batches", height)
    labels = []
    for batch_index, (batch, rows, _) in enumerate(data):
        arrivals = sorted((row for row in rows if row["event"] == "arrival"), key=lambda row: int(row["time_ns"]))
        grouped = {}
        for row in rows:
            if row["attempt_id"]:
                grouped.setdefault(row["attempt_id"], []).append(row)
        for arrival in arrivals:
            attempt_rows = grouped.get(arrival["attempt_id"], [])
            events = {row["event"]: row for row in attempt_rows}
            y = len(labels)
            short_id = arrival["request_id"][-4:]
            label = f"{batch['mode'].upper()} · {short_id} · T{arrival['attempt']}"
            labels.append(label)
            arrival_time = arrival["t"]
            end_row = events.get("release", events.get("canceled"))
            if not end_row:
                continue
            end_time = end_row["t"]
            admission = events.get("admission")
            if admission is None:
                ax.barh(y, max(0, end_time-arrival_time), left=arrival_time, height=.62,
                        color=GOLD, hatch="...", edgecolor=INK, lw=.25)
                if end_row["event"] == "canceled":
                    ax.plot(end_time, y, marker="x", color=RED, ms=5, mew=1.4)
                continue
            start_time = admission["t"]
            if start_time > arrival_time:
                ax.barh(y, start_time-arrival_time, left=arrival_time, height=.62,
                        color=GOLD, hatch="...", edgecolor=INK, lw=.25)
            search_return = next((row for row in attempt_rows if row["event"] == "return"), None)
            timeout = search_return is not None and search_return["status"] == "DeadlineExceeded"
            cut = min(end_time, max(start_time, search_return["t"])) if timeout else end_time
            ax.barh(y, max(0, cut-start_time), left=start_time, height=.62, color=BLUE)
            if end_time > cut:
                ax.barh(y, end_time-cut, left=cut, height=.62, color=RED, hatch="///", edgecolor="white", lw=0)
    xmax = max(row["t"] for _, _, rate in data for row in rate) * 1.03
    ax.set(yticks=range(len(labels)), yticklabels=labels, xlim=(0, xmax),
           xlabel="Time from the first Rate arrival in each batch (ms)", ylim=(-1, len(labels)))
    ax.tick_params(axis="y", labelsize=6)
    save(fig, "fig01_attempt_timeline", [Patch(facecolor=BLUE, label="Holding the slot"),
         Patch(facecolor=RED, hatch="///", edgecolor="white", label="Holding after Search timeout"),
         Patch(facecolor=GOLD, hatch="...", label="Waiting for admission"),
         plt.Line2D([], [], marker="x", color=RED, linestyle="None", label="Canceled while waiting")])


def batch_steps(data, validation):
    title = "Batch slot occupancy: direct samples and event replay" if validation else "Concurrent demand and slot occupancy across the batch"
    fig, axes = canvas(title, 4.2, 2)
    for ax, (batch, rows, rate) in zip(axes, data):
        x = [row["t"] for row in rate]
        def values(field):
            return [int(row[field]) for row in rate]
        mode = batch["mode"].upper()
        if validation:
            direct, reconstructed = values("occupancy"), values("reconstructed")
            mismatch = sum(a != b for a, b in zip(direct, reconstructed))
            ax.step(x, direct, where="post", color=BLUE, lw=2.6, marker="o", ms=2.5, label="Direct slot sample")
            ax.step(x, reconstructed, where="post", color=INK, lw=1.2, ls="--", label="Replayed transitions")
            ax.text(.98, .84, f"{len(direct)-mismatch}/{len(direct)} events agree", transform=ax.transAxes, ha="right")
            ax.set(yticks=[0, 1], ylim=(-.15, 1.2))
        else:
            for field, color, style, width, label in [
                ("present", BLUE, "-", 2.5, "Present N(t)"),
                ("reconstructed", INK, "--", 1.3, "Holding slot O(t)"),
                ("waiting", RED, ":", 1.6, "Waiting Q(t)")]:
                ax.step(x, values(field), where="post", color=color, ls=style, lw=width, label=label)
            ax.set(yticks=range(0, int(batch["peak_present"])+2), ylim=(-.4, int(batch["peak_present"])+1.2))
        ax.set_ylabel(mode, rotation=0, labelpad=20, va="center", weight="bold")
        ax.set_xlim(0, max(x) * 1.02)
    axes[-1].set_xlabel("Time from the first Rate arrival in each batch (ms)")
    save(fig, "fig02_occupancy_validation" if validation else "fig03_concurrent_demand",
         axes[0].get_legend_handles_labels()[0])


def batch_breakdown(data):
    fig, (ax,) = canvas("Slot time accumulated by attempt number", 2.8)
    rows = read("attempts.csv")
    colors = [BLUE, GOLD]
    for y, (batch, _, _) in zip([1, 0], data):
        prefix = batch["run_name"] + "/"
        selected = [row for row in rows if row["run_name"].startswith(prefix)]
        totals = []
        for attempt_no in ("1", "2"):
            totals.append(sum(float(row["occupancy_ms"]) for row in selected if row["attempt"] == attempt_no))
        left = 0
        for i, value in enumerate(totals):
            ax.barh(y, value, left=left, height=.48, color=colors[i])
            if value > 30:
                ax.text(left+value/2, y, f"T{i+1} {value:.1f}", color="white" if i == 0 else INK,
                        ha="center", va="center", fontsize=8)
            left += value
        ax.text(left+max(totals+[1])*.015, y, f"{left:.1f} ms", va="center", weight="bold")
    ax.set(xlim=(0, max(float(batch["total_slot_occupancy_ms"]) for batch, _, _ in data)*1.2),
           ylim=(-.8, 1.5), yticks=[1, 0], yticklabels=[data[0][0]["mode"].upper(), data[1][0]["mode"].upper()],
           xlabel="Sum of slot occupancy across requests (ms)")
    save(fig, "fig04_occupancy_breakdown", [Patch(color=BLUE, label="First attempts"), Patch(color=GOLD, label="Retries")])


def plot_batches(args):
    data = [load_batch("off", args.off), load_batch("on", args.on)]
    OUT.mkdir(exist_ok=True)
    batch_timeline(data)
    batch_steps(data, True)
    batch_steps(data, False)
    batch_breakdown(data)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for mode in ("off","on"):
        parser.add_argument("--"+mode,help="Run folder name (default: latest)")
    args = parser.parse_args()
    batch_rows = read("batch_summary.csv")
    if batch_rows:
        plot_batches(args)
        raise SystemExit(0)
    data = [load("off",args.off),load("on",args.on)]
    OUT.mkdir(exist_ok=True)
    limit = max(rate[-1]["t"] for rate,_ in data)*1.07
    timeline(data,limit)
    steps(data,limit,True)
    steps(data,limit,False)
    breakdown(data)
