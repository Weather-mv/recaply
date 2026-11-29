import {
  AlertTriangle, ArrowDown, ArrowUp, Check, ClipboardCopy, Copy, Download, Facebook, FileText, Ghost, Instagram, Linkedin,
  Loader2, Music2, PenLine, Plus, RefreshCw, Sparkles, Trash2, Twitter, UserRound, Wand2, X, Youtube, type LucideIcon,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type TextareaHTMLAttributes } from "react";
import { useSearchParams } from "react-router-dom";
import { AppShell } from "@/components/layout/AppShell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input, Label, Select } from "@/components/ui/input";
import { api, ApiError } from "@/lib/api";
import { cn } from "@/lib/utils";

// ---------------------------------------------------------------- types

interface Platform {
  key: string; label: string; network: string; format: "short" | "video" | "long" | "carousel" | "text";
  aspect: string; size: string; length: [number, number, number]; hook_window: number; max_beat: number; wpm: number;
  safe_zone: string; caption_max: number; fold: number; hashtags: [number, number]; item_max: number; rules: string[];
  unit: string; timed: boolean;
}
interface Formula { id: number; name: string; template: string; example: string; on_screen: string; best_for: string; trap: string }
interface CheckRow { score: number; detail: string }
interface Hook {
  formula: number | null; formula_name?: string; spoken: string; on_screen: string; score?: number; verdict?: string;
  weakest?: string; checks?: Record<string, CheckRow>; flags?: string[];
}
interface Beat {
  label: string; spoken: string; on_screen: string; visual: string; shot: string; camera: string; broll: string; sfx: string;
  music: string; start?: number; dur?: number; words?: number; flags?: string[];
}
interface Script {
  id: number; platform: string; title: string; idea: string; length: number; tone: string; hook: number; by: string;
  hooks: Hook[]; beats: Beat[]; caption: string; hashtags: string[]; thumbnail: string; music: string; questions: string[];
  notes: string[]; tells: { name: string; fix: string }[]; placeholders: string[]; fixed: number; total: number; wpm: number;
  human: { score: number | null; verdict: string; checks: Record<string, CheckRow> };
  source?: { job_id: string; clip_id?: number; label: string; project: string } | null; updated: number;
}
interface Summary {
  id: number; title: string; platform: string; length: number; total: number; beats: number; hook_score: number | null;
  hook: string; by: string; human: number | null; updated: number;
}
interface Options {
  platforms: Platform[]; groups: { label: string; platforms: string[] }[]; formulas: Formula[]; tones: string[];
  shots: string[]; voice_fields: { key: string; label: string }[]; ai: string | null;
}
interface Source { job_id: string; title: string; clips: { id: number; title: string; time: string; hook: string }[] }

const NET_ICON: Record<string, LucideIcon> = {
  tiktok: Music2, instagram: Instagram, youtube: Youtube, facebook: Facebook, linkedin: Linkedin, x: Twitter, snapchat: Ghost,
};
const NET_COLOR: Record<string, string> = {
  tiktok: "#25f4ee", instagram: "#e1306c", youtube: "#ff0033", facebook: "#1877f2", linkedin: "#0a66c2", x: "#8b98a5", snapchat: "#fffc00",
};
const CAMERA = ["static", "push in", "pull out", "zoom cut", "whip", "pan", "handheld", "tilt"];
const LONG_FIELDS = ["what_i_do", "audience", "samples", "positions", "off_limits", "proof"];

const msg = (e: unknown) => (e instanceof ApiError ? e.message : "That didn't work.");
const tc = (s = 0) => `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, "0")}`;
const scoreTone = (v?: number | null) =>
  v == null ? "text-muted-foreground" : v >= 70 ? "text-emerald-600 dark:text-emerald-400" : v >= 50 ? "text-amber-600 dark:text-amber-400" : "text-red-600 dark:text-red-400";
const ratio = (aspect: string) => {
  const [w, h] = aspect.split(":").map(Number);
  return w && h ? `${w} / ${h}` : "9 / 16";
};

function NetIcon({ network, className }: { network: string; className?: string }) {
  const I = NET_ICON[network] ?? FileText;
  return <I className={cn("size-4 shrink-0", className)} style={{ color: NET_COLOR[network] }} aria-hidden />;
}

function Textarea({ className, ...props }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return (
    <textarea
      className={cn("w-full rounded-lg border border-input bg-white/[.03] px-3 py-2 text-sm leading-relaxed placeholder:text-muted-foreground/70 focus-visible:border-primary/60", className)}
      {...props}
    />
  );
}

// ---------------------------------------------------------------- new script

function NewScript({ opts, onMade }: { opts: Options; onMade: (s: Script) => void }) {
  const [idea, setIdea] = useState("");
  const [platform, setPlatform] = useState("tiktok");
  const p = opts.platforms.find((x) => x.key === platform)!;
  const [length, setLength] = useState(p.length[2]);
  const [tone, setTone] = useState("punchy");
  const [extra, setExtra] = useState("");
  const [sources, setSources] = useState<Source[]>([]);
  const [job, setJob] = useState("");
  const [clip, setClip] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  useEffect(() => setLength(p.length[2]), [p]);
  useEffect(() => {
    api<{ sources: Source[] }>("/api/scripts/sources").then((r) => setSources(r.sources)).catch(() => undefined);
  }, []);
  const src = sources.find((s) => s.job_id === job);
  const go = async () => {
    setBusy(true);
    setErr("");
    try {
      const r = await api<{ script: Script }>("/api/scripts", {
        json: { idea, platform, length, tone, extra, source: job ? { job_id: job, clip_id: clip === "" ? undefined : Number(clip) } : undefined },
      });
      onMade(r.script);
      setIdea("");
    } catch (e) {
      setErr(msg(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="surface space-y-4 rounded-xl p-5">
      <h2 className="flex items-center gap-2 text-lg font-semibold"><PenLine className="size-5 text-primary" /> New script</h2>
      <div>
        <Label htmlFor="sc-idea">The idea</Label>
        <Textarea id="sc-idea" rows={3} value={idea} onChange={(e) => setIdea(e.target.value)}
          placeholder="One specific true thing: what happened, to whom, and what it cost or gave. e.g. “I edit a GTA clip in 4 minutes with one preset”" />
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <Label htmlFor="sc-job">Or write from a project</Label>
          <Select id="sc-job" value={job} onChange={(e) => { setJob(e.target.value); setClip(""); }}>
            <option value="">No project</option>
            {sources.map((s) => <option key={s.job_id} value={s.job_id}>{s.title}</option>)}
          </Select>
        </div>
        <div>
          <Label htmlFor="sc-clip">Clip</Label>
          <Select id="sc-clip" value={clip} disabled={!src} onChange={(e) => setClip(e.target.value)}>
            <option value="">The whole video</option>
            {src?.clips.map((c) => <option key={c.id} value={c.id}>{c.time ? `${c.time} · ` : ""}{c.title}</option>)}
          </Select>
        </div>
      </div>
      <div>
        <Label>Platform</Label>
        <div className="space-y-2">
          {opts.groups.map((g) => (
            <div key={g.label} className="flex flex-wrap items-center gap-1.5">
              <span className="w-24 shrink-0 text-xs font-medium uppercase tracking-wide text-muted-foreground">{g.label}</span>
              {g.platforms.map((k) => {
                const x = opts.platforms.find((y) => y.key === k)!;
                return (
                  <button key={k} type="button" onClick={() => setPlatform(k)} aria-pressed={platform === k}
                    className={cn("inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-sm transition-colors",
                      platform === k ? "border-primary bg-primary/10 text-foreground" : "border-input hover:bg-white/[.06]")}>
                    <NetIcon network={x.network} /> {x.label}
                  </button>
                );
              })}
            </div>
          ))}
        </div>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <Label htmlFor="sc-len">Length ({p.unit}, {p.length[0]}–{p.length[1]})</Label>
          <Input id="sc-len" type="number" min={p.length[0]} max={p.length[1]} value={length} onChange={(e) => setLength(Number(e.target.value))} />
        </div>
        <div>
          <Label htmlFor="sc-tone">Tone</Label>
          <Select id="sc-tone" value={tone} onChange={(e) => setTone(e.target.value)}>
            {opts.tones.map((t) => <option key={t} value={t}>{t[0].toUpperCase() + t.slice(1)}</option>)}
          </Select>
        </div>
      </div>
      <div>
        <Label htmlFor="sc-extra">Anything else (optional)</Label>
        <Input id="sc-extra" value={extra} onChange={(e) => setExtra(e.target.value)} placeholder="e.g. mention the free preset, keep it under 20 seconds, Hinglish" />
      </div>
      {err && <p role="alert" className="rounded-lg bg-red-500/10 px-4 py-3 text-red-600 dark:text-red-400">{err}</p>}
      <div className="flex flex-wrap items-center gap-3">
        <Button size="lg" disabled={busy || (!idea.trim() && !job)} onClick={go}>
          {busy ? <Loader2 className="animate-spin" /> : <Sparkles />} {busy ? "Writing…" : "Write it"}
        </Button>
        <p className="text-sm text-muted-foreground">
          {opts.ai ? <>Written by <span className="font-medium text-foreground">{opts.ai}</span>, then checked on this PC.</>
            : <>No AI set up: you get a structure to fill in. Add a free Groq or Gemini key in Settings to have it written.</>}
        </p>
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- voice profile

function VoicePanel({ opts, onClose }: { opts: Options; onClose: () => void }) {
  const [voice, setVoice] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  useEffect(() => {
    api<{ voice: Record<string, string> }>("/api/scripts/voice").then((r) => setVoice(r.voice)).catch(() => undefined);
  }, []);
  const save = async () => {
    setBusy(true);
    try {
      await api("/api/scripts/voice", { method: "PUT", json: voice });
      setNote("Saved. Every new script is written in this voice.");
    } catch (e) {
      setNote(msg(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="surface space-y-4 rounded-xl p-5">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 text-lg font-semibold"><UserRound className="size-5 text-primary" /> Your voice</h2>
          <p className="text-sm text-muted-foreground">Ten minutes here is the difference between scripts you shoot and scripts you rewrite. Paste three of your own scripts or captions in the samples box.</p>
        </div>
        <Button variant="ghost" size="icon" aria-label="Close" onClick={onClose}><X /></Button>
      </div>
      <div className="grid gap-3 md:grid-cols-2">
        {opts.voice_fields.map((f) => (
          <div key={f.key} className={cn(LONG_FIELDS.includes(f.key) && "md:col-span-2")}>
            <Label htmlFor={`v-${f.key}`}>{f.label}</Label>
            {LONG_FIELDS.includes(f.key) ? (
              <Textarea id={`v-${f.key}`} rows={f.key === "samples" ? 5 : 2} value={voice[f.key] ?? ""} onChange={(e) => setVoice({ ...voice, [f.key]: e.target.value })} />
            ) : (
              <Input id={`v-${f.key}`} value={voice[f.key] ?? ""} onChange={(e) => setVoice({ ...voice, [f.key]: e.target.value })} />
            )}
          </div>
        ))}
      </div>
      <div className="flex items-center gap-3">
        <Button disabled={busy} onClick={save}>{busy ? <Loader2 className="animate-spin" /> : <Check />} Save voice</Button>
        {note && <p role="status" className="text-sm text-muted-foreground">{note}</p>}
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- hooks

function ScoreBar({ value }: { value?: number }) {
  const v = Math.max(0, Math.min(100, value ?? 0));
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/[.08]" aria-hidden>
      <div className={cn("h-full rounded-full", v >= 70 ? "bg-emerald-500" : v >= 50 ? "bg-amber-500" : "bg-red-500")} style={{ width: `${v}%` }} />
    </div>
  );
}

function HookCard({ h, active, onUse }: { h: Hook; active: boolean; onUse: () => void }) {
  const [open, setOpen] = useState(false);
  return (
    <div className={cn("flex flex-col gap-2 rounded-xl border p-4", active ? "border-primary bg-primary/[.06]" : "border-input")}>
      <div className="flex items-center justify-between gap-2">
        <span className={cn("text-2xl font-bold tabular-nums", scoreTone(h.score))}>{Math.round(h.score ?? 0)}</span>
        <span className="text-right text-xs text-muted-foreground">{h.verdict}{h.formula_name ? ` · ${h.formula_name}` : ""}</span>
      </div>
      <ScoreBar value={h.score} />
      <p className="text-[15px] font-medium leading-snug">“{h.spoken}”</p>
      {h.on_screen && <p className="text-sm text-muted-foreground">On screen: <span className="font-semibold uppercase text-foreground">{h.on_screen}</span></p>}
      {(h.flags ?? []).map((f) => <p key={f} className="text-sm text-red-600 dark:text-red-400">{f}</p>)}
      {open && h.checks && (
        <ul className="space-y-1.5 border-t pt-2 text-xs">
          {Object.entries(h.checks).map(([k, c]) => (
            <li key={k}>
              <div className="flex justify-between"><span className="font-medium">{k.toLowerCase()}</span><span className={scoreTone(c.score)}>{Math.round(c.score)}</span></div>
              <p className="text-muted-foreground">{c.detail}</p>
            </li>
          ))}
        </ul>
      )}
      <div className="mt-auto flex gap-2 pt-1">
        <Button size="sm" variant={active ? "secondary" : "default"} disabled={active} onClick={onUse}>{active ? <><Check /> Opening</> : "Use this hook"}</Button>
        <Button size="sm" variant="ghost" onClick={() => setOpen(!open)}>{open ? "Less" : "Why"}</Button>
      </div>
    </div>
  );
}

function HookTester({ onAdd }: { onAdd: (h: Hook) => void }) {
  const [text, setText] = useState("");
  const [onScreen, setOnScreen] = useState("");
  const [res, setRes] = useState<Hook | null>(null);
  useEffect(() => {
    if (!text.trim()) { setRes(null); return; }
    const t = window.setTimeout(() => {
      api<Hook>("/api/scripts/score-hook", { json: { text } }).then((r) => setRes(r)).catch(() => undefined);
    }, 350);
    return () => window.clearTimeout(t);
  }, [text]);
  return (
    <div className="rounded-xl border border-dashed p-4">
      <Label htmlFor="hook-own">Try your own hook</Label>
      <div className="flex flex-col gap-2 sm:flex-row">
        <Input id="hook-own" value={text} onChange={(e) => setText(e.target.value)} placeholder="Type a first line, it's scored as you type" />
        <Input aria-label="On-screen text" className="sm:w-56" value={onScreen} onChange={(e) => setOnScreen(e.target.value)} placeholder="On screen (6 words)" />
        <Button variant="secondary" disabled={!res} onClick={() => { onAdd({ formula: null, spoken: text, on_screen: onScreen }); setText(""); setOnScreen(""); }}><Plus /> Add</Button>
      </div>
      {res && (
        <p className="mt-2 text-sm">
          <span className={cn("font-bold", scoreTone(res.score))}>{Math.round(res.score ?? 0)} {res.verdict}</span>
          {res.formula_name ? <span className="text-muted-foreground"> · reads as {res.formula_name}</span> : null}
          {res.verdict !== "STRONG" && res.weakest && <span className="text-muted-foreground"> · weakest: {res.weakest.toLowerCase()} ({res.checks?.[res.weakest]?.detail})</span>}
        </p>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- storyboard

function Frame({ p, beat, index }: { p: Platform; beat: Beat; index: number }) {
  const isText = p.format === "text";
  return (
    <div className={cn("relative mx-auto w-full overflow-hidden rounded-lg border bg-gradient-to-b from-zinc-800 to-zinc-950 text-white",
      isText ? "min-h-24" : p.format === "long" || p.aspect === "16:9" ? "max-w-full" : "max-w-[220px]")}
      style={isText ? undefined : { aspectRatio: ratio(p.aspect) }}>
      {isText ? (
        <p className="whitespace-pre-wrap p-3 text-sm leading-snug">{beat.spoken || <span className="opacity-50">Empty post</span>}</p>
      ) : (
        <>
          <div className="absolute left-2 top-2 flex flex-wrap gap-1 text-[11px] font-medium">
            <span className="rounded bg-black/60 px-1.5 py-0.5">{p.format === "carousel" ? `slide ${index + 1}` : beat.shot || "shot"}</span>
            {beat.camera && beat.camera !== "static" && <span className="rounded bg-primary/80 px-1.5 py-0.5">{beat.camera}</span>}
          </div>
          {beat.on_screen && (
            <p className={cn("absolute inset-x-3 text-center font-extrabold uppercase leading-tight [text-shadow:0_2px_6px_rgba(0,0,0,.8)]",
              p.format === "carousel" ? "top-1/3 text-lg" : "top-[22%] text-[15px]")}>{beat.on_screen}</p>
          )}
          <p className="absolute inset-x-2 bottom-2 line-clamp-3 text-center text-[11px] leading-snug text-white/75">{beat.visual}</p>
        </>
      )}
    </div>
  );
}

function BeatCard({ p, beat, index, count, shots, onChange, onMove, onDelete, onAdd }: {
  p: Platform; beat: Beat; index: number; count: number; shots: string[];
  onChange: (b: Beat) => void; onMove: (d: -1 | 1) => void; onDelete: () => void; onAdd: () => void;
}) {
  const [more, setMore] = useState(false);
  const set = (k: keyof Beat, v: string) => onChange({ ...beat, [k]: v });
  const spokenLabel = p.format === "carousel" ? "Body text" : p.format === "text" ? "Post" : "Say";
  const screenLabel = p.format === "carousel" ? "Headline" : "On screen";
  return (
    <article className="surface flex flex-col gap-3 rounded-xl p-4">
      <header className="flex items-center gap-2">
        <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-primary/15 text-sm font-bold text-primary">{index + 1}</span>
        <Input aria-label="Beat label" className="h-8 min-w-0 flex-1 text-xs font-semibold uppercase" value={beat.label} onChange={(e) => set("label", e.target.value)} />
        {p.timed && <span className="shrink-0 whitespace-nowrap text-xs tabular-nums text-muted-foreground">{tc(beat.start)} · {(beat.dur ?? 0).toFixed(1)}s</span>}
      </header>
      {p.format !== "text" && <Frame p={p} beat={beat} index={index} />}
      <div>
        <Label className="text-xs">{spokenLabel}</Label>
        <Textarea rows={p.format === "long" ? 6 : 3} value={beat.spoken} onChange={(e) => set("spoken", e.target.value)} />
      </div>
      {p.format !== "text" && (
        <div>
          <Label className="text-xs">{screenLabel}</Label>
          <Input value={beat.on_screen} onChange={(e) => set("on_screen", e.target.value)} />
        </div>
      )}
      <div>
        <Label className="text-xs">{p.format === "text" ? "Image or media (optional)" : p.format === "carousel" ? "Slide design" : "What we see"}</Label>
        <Input value={beat.visual} onChange={(e) => set("visual", e.target.value)} />
      </div>
      {p.timed && (
        <>
          <button type="button" className="self-start text-xs font-medium text-primary hover:underline" onClick={() => setMore(!more)}>
            {more ? "Hide shot details" : `Shot details${[beat.shot, beat.camera, beat.sfx].filter(Boolean).length ? `: ${[beat.shot, beat.camera, beat.sfx].filter(Boolean).join(" · ")}` : ""}`}
          </button>
          {more && (
            <div className="grid grid-cols-2 gap-2">
              <div><Label className="text-xs">Shot</Label>
                <Select className="h-9" value={beat.shot} onChange={(e) => set("shot", e.target.value)}>
                  {[...new Set([beat.shot, ...shots].filter(Boolean))].map((s) => <option key={s} value={s}>{s}</option>)}
                </Select></div>
              <div><Label className="text-xs">Camera</Label>
                <Select className="h-9" value={beat.camera} onChange={(e) => set("camera", e.target.value)}>
                  {[...new Set(["", beat.camera, ...CAMERA])].map((s) => <option key={s} value={s}>{s || "—"}</option>)}
                </Select></div>
              <div className="col-span-2"><Label className="text-xs">B-roll / graphic</Label><Input className="h-9" value={beat.broll} onChange={(e) => set("broll", e.target.value)} /></div>
              <div><Label className="text-xs">Sound effect</Label><Input className="h-9" value={beat.sfx} onChange={(e) => set("sfx", e.target.value)} /></div>
              <div><Label className="text-xs">Music</Label><Input className="h-9" value={beat.music} onChange={(e) => set("music", e.target.value)} /></div>
            </div>
          )}
        </>
      )}
      {(beat.flags ?? []).map((f) => (
        <p key={f} className="flex items-start gap-1.5 text-sm text-amber-700 dark:text-amber-400"><AlertTriangle className="mt-0.5 size-3.5 shrink-0" />{f}</p>
      ))}
      <footer className="mt-auto flex flex-wrap gap-1 border-t pt-2">
        <Button size="sm" variant="ghost" aria-label="Move up" disabled={index === 0} onClick={() => onMove(-1)}><ArrowUp /></Button>
        <Button size="sm" variant="ghost" aria-label="Move down" disabled={index === count - 1} onClick={() => onMove(1)}><ArrowDown /></Button>
        <Button size="sm" variant="ghost" aria-label="Add a beat after this one" title="Add a beat after this one" onClick={onAdd}><Plus /></Button>
        <Button size="sm" variant="ghost" aria-label="Delete beat" className="ml-auto text-muted-foreground hover:text-red-500" disabled={count <= 1} onClick={onDelete}><Trash2 /></Button>
      </footer>
    </article>
  );
}

// ---------------------------------------------------------------- the editor

function Editor({ script, opts, onSaved, onCreated, onDeleted }: {
  script: Script; opts: Options; onSaved: (s: Script) => void; onCreated: (s: Script) => void; onDeleted: () => void;
}) {
  const [s, setS] = useState<Script>(script);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState<string>("");
  const [note, setNote] = useState("");
  const [toast, setToast] = useState("");
  const [adaptTo, setAdaptTo] = useState("");
  const [confirmDel, setConfirmDel] = useState(false);
  useEffect(() => { setS(script); setDirty(false); setConfirmDel(false); }, [script]);
  const p = opts.platforms.find((x) => x.key === s.platform) ?? opts.platforms[0];
  const edit = (patch: Partial<Script>) => { setS({ ...s, ...patch }); setDirty(true); };
  const flash = (t: string) => { setToast(t); window.setTimeout(() => setToast(""), 3500); };
  const call = async (key: string, fn: () => Promise<void>) => {
    setBusy(key);
    try { await fn(); } catch (e) { flash(msg(e)); } finally { setBusy(""); }
  };
  const save = () => call("save", async () => {
    const r = await api<{ script: Script }>(`/api/scripts/${s.id}`, {
      method: "PUT", json: { title: s.title, hooks: s.hooks, beats: s.beats, caption: s.caption, hashtags: s.hashtags, thumbnail: s.thumbnail, music: s.music, length: s.length, hook: s.hook },
    });
    onSaved(r.script);
    flash("Saved and checked again.");
  });
  const useHook = (i: number) => call("hook", async () => {
    if (dirty) await api(`/api/scripts/${s.id}`, { method: "PUT", json: { beats: s.beats, hooks: s.hooks } });
    const r = await api<{ script: Script }>(`/api/scripts/${s.id}/hook`, { json: { index: i } });
    onSaved(r.script);
  });
  const improve = () => call("improve", async () => {
    if (dirty) await api(`/api/scripts/${s.id}`, { method: "PUT", json: { beats: s.beats, hooks: s.hooks, caption: s.caption } });
    const r = await api<{ script: Script }>(`/api/scripts/${s.id}/improve`, { json: { note } });
    onSaved(r.script);
    setNote("");
    flash("Rewritten and checked again.");
  });
  const adapt = () => call("adapt", async () => {
    const r = await api<{ script: Script }>(`/api/scripts/${s.id}/adapt`, { json: { platform: adaptTo } });
    onCreated(r.script);
    setAdaptTo("");
  });
  const del = () => call("delete", async () => {
    await api(`/api/scripts/${s.id}`, { method: "DELETE" });
    onDeleted();
  });
  const copyText = async () => {
    const text = s.beats.map((b) => (b.spoken + (b.on_screen && p.format !== "text" ? `  [${b.on_screen}]` : "")).trim()).filter(Boolean).join(p.format === "text" ? "\n\n" : "\n");
    try { await navigator.clipboard.writeText(text); flash("Script copied."); } catch { flash("Couldn't copy here."); }
  };
  const setBeat = (i: number, b: Beat) => edit({ beats: s.beats.map((x, j) => (j === i ? b : x)) });
  const move = (i: number, d: -1 | 1) => {
    const beats = [...s.beats];
    [beats[i], beats[i + d]] = [beats[i + d], beats[i]];
    edit({ beats });
  };
  const blank: Beat = { label: "BEAT", spoken: "", on_screen: "", visual: "", shot: p.timed ? "medium" : p.format === "carousel" ? "slide" : "post", camera: "", broll: "", sfx: "", music: "" };
  const fold = s.caption.slice(0, p.fold);
  const capOver = s.caption.length > p.caption_max;
  const human = s.human?.score;
  const issues = s.notes.length + s.tells.length;

  return (
    <div className="space-y-5">
      {/* header */}
      <section className="surface space-y-3 rounded-xl p-5">
        <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
          <span className="inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-foreground"><NetIcon network={p.network} /> {p.label}</span>
          <span>{p.aspect} · {p.size}</span>
          <span>·</span>
          <span>{p.timed ? `~${Math.round(s.total)}s of ${s.length}s at ${s.wpm} wpm` : `${s.beats.length} ${p.unit}`}</span>
          <Badge variant={s.by === "template" ? "warning" : "secondary"}>{s.by === "template" ? "structure to fill in" : s.by.replace("ai:", "written by ")}</Badge>
          {s.source && <Badge variant="outline">from {s.source.label}</Badge>}
        </div>
        <Input aria-label="Title" className="h-11 text-lg font-semibold" value={s.title} onChange={(e) => edit({ title: e.target.value })} />
        {s.idea && <p className="text-sm text-muted-foreground">Idea: {s.idea}</p>}
        <div className="flex flex-wrap items-center gap-2">
          <Button disabled={!dirty || !!busy} onClick={save}>{busy === "save" ? <Loader2 className="animate-spin" /> : <Check />} Save &amp; re-check</Button>
          <Button variant="secondary" onClick={copyText}><ClipboardCopy /> Copy script</Button>
          <Button variant="secondary" asChild><a href={`/api/scripts/${s.id}/export.md`}><Download /> Markdown</a></Button>
          <div className="flex items-center gap-1.5">
            <Select aria-label="Adapt to platform" className="h-10 w-48" value={adaptTo} onChange={(e) => setAdaptTo(e.target.value)}>
              <option value="">Adapt for…</option>
              {opts.platforms.filter((x) => x.key !== p.key).map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
            </Select>
            <Button variant="secondary" disabled={!adaptTo || !!busy} onClick={adapt}>{busy === "adapt" ? <Loader2 className="animate-spin" /> : <Copy />} Adapt</Button>
          </div>
          {confirmDel ? (
            <span className="ml-auto flex items-center gap-2 text-sm">Delete this script?
              <Button size="sm" variant="destructive" disabled={!!busy} onClick={del}>Delete</Button>
              <Button size="sm" variant="ghost" onClick={() => setConfirmDel(false)}>Keep</Button></span>
          ) : (
            <Button variant="ghost" className="ml-auto text-muted-foreground hover:text-red-500" onClick={() => setConfirmDel(true)}><Trash2 /> Delete</Button>
          )}
        </div>
        {toast && <p role="status" className="text-sm text-primary">{toast}</p>}
      </section>

      {/* checks */}
      <section className="surface grid gap-5 rounded-xl p-5 lg:grid-cols-[220px_1fr]">
        <div className="space-y-3">
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Best hook</p>
            <p className={cn("text-3xl font-bold tabular-nums", scoreTone(s.hooks[s.hook]?.score))}>{s.hooks[s.hook] ? Math.round(s.hooks[s.hook].score ?? 0) : "–"}<span className="text-base text-muted-foreground">/100</span></p>
          </div>
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Sounds human</p>
            <p className={cn("text-3xl font-bold tabular-nums", scoreTone(human))}>{human == null ? "–" : Math.round(human)}<span className="text-base text-muted-foreground">{human == null ? " too short" : ` ${s.human.verdict}`}</span></p>
          </div>
          {s.fixed > 0 && <p className="text-sm text-muted-foreground">{s.fixed} machine tell{s.fixed === 1 ? "" : "s"} stripped (em dashes, stock words, hidden characters).</p>}
        </div>
        <div className="space-y-3">
          <h3 className="font-semibold">{issues ? `${issues} thing${issues === 1 ? "" : "s"} to look at` : "Clean: nothing flagged"}</h3>
          <ul className="space-y-1.5 text-[15px]">
            {s.notes.map((n) => <li key={n} className="flex gap-2"><AlertTriangle className="mt-1 size-3.5 shrink-0 text-amber-500" />{n}</li>)}
            {s.tells.map((t) => <li key={t.name} className="flex gap-2"><AlertTriangle className="mt-1 size-3.5 shrink-0 text-amber-500" /><span><span className="font-medium">{t.name}.</span> {t.fix}</span></li>)}
          </ul>
          {s.placeholders.length > 0 && (
            <p className="rounded-lg bg-amber-500/10 px-3 py-2 text-sm text-amber-800 dark:text-amber-300">
              Fill in before shooting: {s.placeholders.join(", ")}
            </p>
          )}
          <div className="flex flex-col gap-2 sm:flex-row">
            <Input aria-label="Note for the rewrite" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Optional note: “funnier”, “mention the preset”, “shorter hook”…" />
            <Button disabled={!!busy || !opts.ai} onClick={improve} title={opts.ai ? "" : "Needs an AI provider"}>
              {busy === "improve" ? <Loader2 className="animate-spin" /> : <Wand2 />} {issues ? "Fix the flags" : "Rewrite"}
            </Button>
          </div>
        </div>
      </section>

      {/* hooks */}
      {s.hooks.length > 0 && (
        <section className="space-y-3">
          <h2 className="text-lg font-semibold">Hooks <span className="text-sm font-normal text-muted-foreground">scored on length, specificity, stakes, front-loading and who it talks to</span></h2>
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {s.hooks.map((h, i) => <HookCard key={`${i}-${h.spoken}`} h={h} active={i === s.hook} onUse={() => useHook(i)} />)}
          </div>
          <HookTester onAdd={(h) => call("hook", async () => {
            const r = await api<{ script: Script }>(`/api/scripts/${s.id}`, { method: "PUT", json: { hooks: [...s.hooks, h], beats: s.beats } });
            const r2 = await api<{ script: Script }>(`/api/scripts/${s.id}/hook`, { json: { index: r.script.hooks.length - 1 } });
            onSaved(r2.script);
          })} />
        </section>
      )}

      {/* storyboard */}
      <section className="space-y-3">
        <h2 className="text-lg font-semibold">{p.format === "text" ? "Posts" : p.format === "carousel" ? "Slides" : "Storyboard"}</h2>
        {p.safe_zone && <p className="text-sm text-muted-foreground">Safe zone: {p.safe_zone}</p>}
        <div className={cn("grid gap-3", p.format === "long" || p.format === "text" ? "md:grid-cols-2" : "sm:grid-cols-2 xl:grid-cols-4")}>
          {s.beats.map((b, i) => (
            <BeatCard key={i} p={p} beat={b} index={i} count={s.beats.length} shots={opts.shots}
              onChange={(nb) => setBeat(i, nb)} onMove={(d) => move(i, d)}
              onDelete={() => edit({ beats: s.beats.filter((_, j) => j !== i) })}
              onAdd={() => edit({ beats: [...s.beats.slice(0, i + 1), { ...blank }, ...s.beats.slice(i + 1)] })} />
          ))}
        </div>
      </section>

      {/* caption */}
      <section className="surface grid gap-4 rounded-xl p-5 lg:grid-cols-2">
        <div className="space-y-3">
          <div>
            <Label htmlFor="sc-cap">Caption <span className={cn("font-normal", capOver && "text-red-500")}>({s.caption.length}/{p.caption_max})</span></Label>
            <Textarea id="sc-cap" rows={6} value={s.caption} onChange={(e) => edit({ caption: e.target.value })} />
          </div>
          <div>
            <Label htmlFor="sc-tags">Hashtags ({p.hashtags[0]}–{p.hashtags[1]} works best)</Label>
            <Input id="sc-tags" value={s.hashtags.map((t) => "#" + t).join(" ")} onChange={(e) => edit({ hashtags: e.target.value.split(/[\s,]+/).map((t) => t.replace(/^#/, "")).filter(Boolean) })} />
          </div>
        </div>
        <div className="space-y-3">
          <div>
            <p className="mb-1.5 text-sm font-medium text-muted-foreground">What people see before “more”</p>
            <div className="rounded-lg border bg-white/[.03] p-3 text-[15px]">
              <span className="whitespace-pre-wrap">{fold.split("\n").slice(0, 2).join("\n")}</span>
              {s.caption.length > fold.length && <span className="text-muted-foreground">… more</span>}
            </div>
          </div>
          <div>
            <Label htmlFor="sc-thumb">{p.format === "carousel" ? "Cover idea" : "Thumbnail idea"}</Label>
            <Input id="sc-thumb" value={s.thumbnail} onChange={(e) => edit({ thumbnail: e.target.value })} />
          </div>
          {p.timed && (
            <div>
              <Label htmlFor="sc-music">Music direction</Label>
              <Input id="sc-music" value={s.music} onChange={(e) => edit({ music: e.target.value })} />
            </div>
          )}
        </div>
      </section>

      {(s.questions.length > 0 || p.rules.length > 0) && (
        <section className="grid gap-4 lg:grid-cols-2">
          {s.questions.length > 0 && (
            <div className="surface rounded-xl p-5">
              <h3 className="mb-2 font-semibold">Before you shoot</h3>
              <ul className="list-disc space-y-1 pl-5 text-[15px]">{s.questions.map((q) => <li key={q}>{q}</li>)}</ul>
            </div>
          )}
          <div className="surface rounded-xl p-5">
            <h3 className="mb-2 font-semibold">{p.label} rules it was written to</h3>
            <ul className="list-disc space-y-1 pl-5 text-sm text-muted-foreground">{p.rules.map((r) => <li key={r}>{r}</li>)}</ul>
          </div>
        </section>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- page

export default function Scripts() {
  const [params, setParams] = useSearchParams();
  const [opts, setOpts] = useState<Options | null>(null);
  const [list, setList] = useState<Summary[]>([]);
  const [current, setCurrent] = useState<Script | null>(null);
  const [voice, setVoice] = useState(false);
  const [err, setErr] = useState("");
  const top = useRef<HTMLDivElement>(null);
  const openId = Number(params.get("id") || 0);

  const loadList = useCallback(async () => {
    try {
      const r = await api<{ scripts: Summary[] }>("/api/scripts");
      setList(r.scripts);
    } catch (e) {
      setErr(msg(e));
    }
  }, []);
  useEffect(() => {
    api<Options>("/api/scripts/options").then(setOpts).catch((e) => setErr(msg(e)));
    void loadList();
  }, [loadList]);
  useEffect(() => {
    if (!openId) { setCurrent(null); return; }
    if (current?.id === openId) return;
    api<{ script: Script }>(`/api/scripts/${openId}`).then((r) => setCurrent(r.script)).catch((e) => setErr(msg(e)));
  }, [openId]); // eslint-disable-line react-hooks/exhaustive-deps
  const open = (s: Script) => {
    setCurrent(s);
    setParams({ id: String(s.id) });
    void loadList();
    top.current?.scrollIntoView({ behavior: "smooth" });
  };
  const byId = useMemo(() => Object.fromEntries((opts?.platforms ?? []).map((p) => [p.key, p])), [opts]);

  return (
    <AppShell crumbs={[{ label: "Scripts" }]} wide>
      <div ref={top} className="flex flex-wrap items-end gap-3">
        <div className="flex-1">
          <h1 className="text-2xl font-bold tracking-tight">Scripts</h1>
          <p className="text-muted-foreground">Scripts and storyboards for TikTok, Reels, Shorts, YouTube, LinkedIn, X and Facebook: three scored hooks, timed beats with shots, on-screen text and a caption.</p>
        </div>
        <Button variant="secondary" onClick={() => setVoice(!voice)}><UserRound /> Your voice</Button>
        {current && <Button variant="secondary" onClick={() => { setCurrent(null); setParams({}); }}><Plus /> New script</Button>}
      </div>
      {err && <p role="alert" className="mt-4 rounded-lg bg-red-500/10 px-4 py-3 text-red-600 dark:text-red-400">{err}</p>}
      {!opts ? (
        <div className="mt-10 flex justify-center"><Loader2 className="size-6 animate-spin text-muted-foreground" /></div>
      ) : (
        <div className="mt-5 grid gap-5 xl:grid-cols-[minmax(0,1fr)_320px]">
          <div className="min-w-0 space-y-5">
            {voice && <VoicePanel opts={opts} onClose={() => setVoice(false)} />}
            {current ? (
              <Editor script={current} opts={opts} onSaved={(s) => { setCurrent(s); void loadList(); }} onCreated={open}
                onDeleted={() => { setCurrent(null); setParams({}); void loadList(); }} />
            ) : (
              <NewScript opts={opts} onMade={open} />
            )}
          </div>
          <aside className="space-y-2">
            <h2 className="flex items-center justify-between font-semibold">Your scripts <Button size="sm" variant="ghost" aria-label="Refresh" onClick={loadList}><RefreshCw /></Button></h2>
            {list.length === 0 && <p className="text-sm text-muted-foreground">Nothing yet. Write your first one.</p>}
            {list.map((x) => {
              const p = byId[x.platform];
              return (
                <button key={x.id} type="button" onClick={() => setParams({ id: String(x.id) })}
                  className={cn("surface block w-full rounded-xl p-3 text-left transition-colors hover:bg-white/[.06]", current?.id === x.id && "ring-2 ring-primary")}>
                  <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
                    {p && <NetIcon network={p.network} className="size-3.5" />} {p?.label ?? x.platform}
                    <span className="ml-auto">{new Date(x.updated * 1000).toLocaleDateString()}</span>
                  </span>
                  <span className="mt-1 line-clamp-2 block font-medium">{x.title || x.hook || "Untitled"}</span>
                  <span className="mt-1 flex gap-3 text-xs text-muted-foreground">
                    {x.hook_score != null && <span>hook <span className={scoreTone(x.hook_score)}>{Math.round(x.hook_score)}</span></span>}
                    {x.human != null && <span>human <span className={scoreTone(x.human)}>{Math.round(x.human)}</span></span>}
                    <span>{x.beats} {p?.timed ? "beats" : p?.unit ?? ""}</span>
                  </span>
                </button>
              );
            })}
          </aside>
        </div>
      )}
    </AppShell>
  );
}
