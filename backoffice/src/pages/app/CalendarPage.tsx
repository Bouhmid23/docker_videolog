import { Fragment, useEffect, useMemo, useState } from "react";
import {
  ActionIcon,
  Avatar,
  Badge,
  Button,
  Collapse,
  Divider,
  Group,
  Input,
  Menu,
  Modal,
  Paper,
  Progress,
  ScrollArea,
  Select,
  SegmentedControl,
  Stack,
  Text,
  Textarea,
  TextInput,
  ThemeIcon,
  Title,
  Tooltip,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarDays, Check, ChevronDown, ChevronLeft, ChevronRight, ChevronUp, Download, Flag, Layers, Plus, Trash2, Video } from "lucide-react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../../auth/AuthProvider";
import { WorkoutIntensityBar } from "../../components/planning/WorkoutIntensityBar";
import { confirmAction } from "../../components/ui/confirm";
import { ApiError, apiFetch } from "../../lib/api";
import { SPORTS, formatSportLabel } from "../../lib/constants";
import { effortLevel, sessionEffort } from "../../lib/effort";
import { summarizeBlocks } from "../../lib/workoutText";
import { auth } from "../../lib/firebase";
import { sportVisual } from "../../lib/sportVisual";
import type { CalendarResponse, GoalItem, OrgMember, PlannedWorkout, WorkoutComment, WorkoutTemplate } from "../../types";

/* ───────── Dates (tout en UTC, au format AAAA-MM-JJ) ───────── */

const DAY = 86_400_000;
const fromIso = (s: string) => new Date(`${s}T00:00:00Z`);
const isoDate = (d: Date) => d.toISOString().slice(0, 10);
const addDays = (d: Date, n: number) => new Date(d.getTime() + n * DAY);
const mondayOf = (d: Date) => {
  const day = d.getUTCDay();
  return addDays(new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate())), day === 0 ? -6 : 1 - day);
};
const firstOfMonth = (d: Date) => new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 1));
const addMonths = (d: Date, n: number) => new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + n, 1));
const todayIso = () => isoDate(new Date());

const longDate = (s: string) =>
  fromIso(s).toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" });
const shortDay = (s: string) =>
  fromIso(s).toLocaleDateString("fr-FR", { weekday: "short", day: "numeric", timeZone: "UTC" });

function fmtDur(sec: number): string {
  const min = Math.round(sec / 60);
  if (min < 60) return `${min} min`;
  const h = Math.floor(min / 60);
  const m = min % 60;
  return m === 0 ? `${h} h` : `${h} h ${String(m).padStart(2, "0")}`;
}

function isWorkoutPast(w: PlannedWorkout): boolean {
  const today = todayIso();
  if (w.date < today) return true;
  if (w.date > today) return false;
  if (!w.start_time) return false;
  const startMs = new Date(`${w.date}T${w.start_time}:00`).getTime();
  if (!Number.isFinite(startMs)) return false;
  return Date.now() > startMs + Math.max(1800, w.estimated_duration_s || 3600) * 1000;
}

const initials = (name: string) =>
  name
    .split(/[\s@.]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase())
    .join("");

const memberName = (m: OrgMember) =>
  `${m.first_name ?? ""} ${m.last_name ?? ""}`.trim() || m.email || m.uid;


const EFFORTS = [
  { value: "easy", label: "Facile", pct: 65 },
  { value: "moderate", label: "Modéré", pct: 80 },
  { value: "hard", label: "Dur", pct: 92 },
  { value: "very_hard", label: "Très dur", pct: 105 },
];

const STATUS: Record<string, { label: string; color: string } | undefined> = {
  done: { label: "Faite", color: "teal" },
  partial: { label: "Faite en partie", color: "orange" },
  missed: { label: "Manquée", color: "red" },
};

/* Séance passée sans sortie reçue : c'est au coach de dire si elle a eu lieu */
const needsConfirm = (w: PlannedWorkout) => w.status === "planned" && !w.activity_id && isWorkoutPast(w);
const TO_CONFIRM = { label: "À confirmer", color: "yellow" };
const statusOf = (w: PlannedWorkout) => (needsConfirm(w) ? TO_CONFIRM : STATUS[w.status]);
const MOTIFS = ["Absent", "Annulée", "Blessé ou malade", "Autre"];
const motifOf = (w: PlannedWorkout) =>
  w.status === "missed"
    ? (w.coach_note ?? "")
        .split("\n")
        .find((l) => l.startsWith("Motif :"))
        ?.slice(7)
        .trim()
    : undefined;

const PRIORITY_LABEL: Record<string, string> = {
  A: "Objectif principal",
  B: "Objectif secondaire",
  C: "Pour s'entraîner",
};
const PRIORITY_COLOR: Record<string, string> = { A: "yellow", B: "orange", C: "gray" };

/* ───────── Carte d'une séance (vue semaine) ───────── */

/* Une couleur par plan, différente des couleurs de statut */
const PLAN_COLORS = ["#9775fa", "#f783ac", "#66d9e8", "#a9e34b", "#748ffc", "#e599f7"];
type PlanTag = { name: string; color: string };
const DELETED_PLAN: PlanTag = { name: "Plan supprimé", color: "#98a3b0" };

function WorkoutCard({ w, plan, onOpen }: { w: PlannedWorkout; plan?: PlanTag; onOpen: (w: PlannedWorkout) => void }) {
  const v = sportVisual(w.sport);
  const st = statusOf(w);
  const effort = sessionEffort(w.blocks);
  return (
    <Paper
      withBorder
      radius="md"
      p="xs"
      className="vl-row vl-row-bordered"
      role="button"
      tabIndex={0}
      onClick={() => onOpen(w)}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onOpen(w);
        }
      }}
      style={{
        borderLeft: `4px solid ${st?.color === "teal" ? "#3ddc97" : v.color}`,
        background: "var(--vl-panel)",
      }}
    >
      <Stack gap={4}>
        <Group gap={6} wrap="nowrap">
          <v.icon size={15} color={v.color} aria-hidden style={{ flexShrink: 0 }} />
          {w.start_time && (
            <Text size="xs" c="dimmed" fw={600}>
              {w.start_time}
            </Text>
          )}
          {plan && (
            <Tooltip withArrow label={plan.name} events={{ hover: true, focus: true, touch: true }}>
              <span aria-label={`Plan : ${plan.name}`} style={{ marginLeft: "auto", display: "inline-flex" }}>
                <Layers size={14} color={plan.color} />
              </span>
            </Tooltip>
          )}
        </Group>
        {st && (
          <Badge
            size="xs"
            variant="light"
            color={st.color}
            style={{ alignSelf: "flex-start" }}
            leftSection={st.color === "teal" ? <Check size={10} /> : undefined}
          >
            {st.label}
          </Badge>
        )}
        <Text size="sm" fw={700} lineClamp={2}>
          {w.title}
        </Text>
        <Group gap={6} wrap="wrap">
          {w.estimated_duration_s > 0 && (
            <Text size="xs" c="dimmed">
              {fmtDur(w.estimated_duration_s)}
            </Text>
          )}
          {effort && (
            <Text size="xs" fw={600} c={effort.color}>
              {effort.label}
            </Text>
          )}
          {w.compliance && (
            <Badge size="xs" variant="light" color={w.compliance.color === "green" ? "teal" : w.compliance.color}>
              {w.compliance.score}% respecté
            </Badge>
          )}
        </Group>
      </Stack>
    </Paper>
  );
}

/* ───────── Page ───────── */

export function CalendarPage() {
  const { me, activeMembership } = useAuth();
  const orgId = activeMembership?.org_id ?? "";
  const role = activeMembership?.role ?? "athlete";
  const isStaff = role === "owner" || role === "admin" || role === "coach";
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [view, setView] = useState<"week" | "month">("week");
  /* Le sportif et le jour à montrer viennent du lien (?uid=…&date=…) ; depuis le menu, rien n'est choisi */
  const [params, setParams] = useSearchParams();
  const selectedUid = params.get("uid") ?? "";
  const setSelectedUid = (uid: string) => setParams({ uid }, { replace: true });
  const selectedGroupId = params.get("group") ?? "";
  const [anchor, setAnchor] = useState(() => {
    const d = fromIso(params.get("date") ?? "");
    return mondayOf(Number.isNaN(d.getTime()) ? new Date() : d);
  });

  const [addOpened, { open: openAdd, close: closeAdd }] = useDisclosure(false);
  const [addDate, setAddDate] = useState(todayIso);
  const [addStartTime, setAddStartTime] = useState("18:00");
  const [addTemplateId, setAddTemplateId] = useState<string | null>(null);
  const [addTitle, setAddTitle] = useState("");
  const [addAdvanced, setAddAdvanced] = useState(false);
  const [addHours, setAddHours] = useState("");
  const [addMinutes, setAddMinutes] = useState("");
  const [addEffort, setAddEffort] = useState("moderate");
  const [addSport, setAddSport] = useState("cyclisme");

  const [goalOpened, { open: openGoal, close: closeGoal }] = useDisclosure(false);
  const [goalTitle, setGoalTitle] = useState("");
  const [goalDate, setGoalDate] = useState(todayIso);
  const [goalSport, setGoalSport] = useState("cyclisme");
  const [goalPriority, setGoalPriority] = useState<"A" | "B" | "C">("A");
  const [goalNotes, setGoalNotes] = useState("");
  const [goalDetail, setGoalDetail] = useState<GoalItem | null>(null);

  const [detailId, setDetailId] = useState<string | null>(null);
  const [moveDate, setMoveDate] = useState("");
  const [moveTime, setMoveTime] = useState("");
  const [commentBody, setCommentBody] = useState("");
  const [linkActivityId, setLinkActivityId] = useState<string | null>(null);
  const [motif, setMotif] = useState<string | null>(null);
  const [editH, setEditH] = useState("");
  const [editM, setEditM] = useState("");
  const [editEffort, setEditEffort] = useState("moderate");
  const [editAdvanced, setEditAdvanced] = useState(false);
  const [listKind, setListKind] = useState<"workouts" | "goals" | null>(null);
  const [pendingStatus, setPendingStatus] = useState<"planned" | "done" | "missed" | null>(null);

  /* Période affichée */
  const range = useMemo(() => {
    if (view === "week") {
      return { from: anchor, to: addDays(anchor, 6) };
    }
    const start = mondayOf(anchor);
    const last = addDays(addMonths(anchor, 1), -1);
    const end = addDays(mondayOf(last), 6);
    return { from: start, to: end };
  }, [view, anchor]);
  const days = useMemo(() => {
    const n = Math.round((range.to.getTime() - range.from.getTime()) / DAY) + 1;
    return Array.from({ length: n }, (_, i) => isoDate(addDays(range.from, i)));
  }, [range]);
  const fromStr = isoDate(range.from);
  const toStr = isoDate(range.to);

  const periodLabel =
    view === "week"
      ? `${fromIso(fromStr).toLocaleDateString("fr-FR", { day: "numeric", month: "long", timeZone: "UTC" })} – ${fromIso(
          toStr
        ).toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" })}`
      : anchor.toLocaleDateString("fr-FR", { month: "long", year: "numeric", timeZone: "UTC" });

  const shift = (dir: 1 | -1) => setAnchor((a) => (view === "week" ? addDays(a, 7 * dir) : addMonths(a, dir)));
  const goToday = () => setAnchor(view === "week" ? mondayOf(new Date()) : firstOfMonth(new Date()));
  const changeView = (v: "week" | "month") => {
    // On part du milieu de la période affichée pour rester sur le bon mois / la bonne semaine.
    const middle = view === "week" ? addDays(anchor, 3) : addDays(anchor, 14);
    setView(v);
    setAnchor(v === "week" ? mondayOf(middle) : firstOfMonth(middle));
  };
  const showDate = (dateStr: string) => {
    const d = fromIso(dateStr);
    setAnchor(view === "week" ? mondayOf(d) : firstOfMonth(d));
  };

  /* Données */
  const { data: membersData } = useQuery<{ members: OrgMember[] }>({
    queryKey: ["members", orgId, "athlete"],
    queryFn: () => apiFetch<{ members: OrgMember[] }>(`/v1/orgs/${orgId}/members?role=athlete`),
    enabled: Boolean(orgId && isStaff),
  });
  const athletes = membersData?.members ?? [];
  const { data: pendingGoalsData } = useQuery<{ items: GoalItem[] }>({
    queryKey: ["goals", orgId, "pending"],
    queryFn: () => apiFetch<{ items: GoalItem[] }>(`/v1/orgs/${orgId}/goals?pending_result=true`),
    enabled: Boolean(orgId && isStaff),
  });
  const allPendingGoals = pendingGoalsData?.items ?? [];
  const effectiveUid = isStaff
    ? athletes.some((a) => a.uid === selectedUid)
      ? selectedUid
      : ""
    : (me?.uid ?? "");
  const { data: groupsData } = useQuery<{ groups: { id: string; name: string }[] }>({
    queryKey: ["groups", orgId],
    queryFn: () => apiFetch<{ groups: { id: string; name: string }[] }>(`/v1/orgs/${orgId}/groups`),
    enabled: Boolean(orgId && isStaff),
  });
  const groups = groupsData?.groups ?? [];
  const groupId = isStaff && !effectiveUid && groups.some((g) => g.id === selectedGroupId) ? selectedGroupId : "";
  const groupAthletes = athletes
    .filter((a) => groupId && a.group_ids?.includes(groupId))
    .sort((a, b) => memberName(a).localeCompare(memberName(b), "fr"));
  const nameOf = (uid: string) => {
    const m = athletes.find((a) => a.uid === uid);
    return m ? memberName(m) : "";
  };
  const chooseGroup = (id: string) => {
    if (view === "month") changeView("week"); // la vue d'un groupe se lit à la semaine
    setParams({ group: id }, { replace: true });
  };
  /* Comme les séances : seulement ceux affichés (le tableau de bord montre tout le club) */
  const pendingGoals = allPendingGoals.filter((g) =>
    groupId ? groupAthletes.some((a) => a.uid === g.uid) : g.uid === effectiveUid
  );
  const selectedAthlete = athletes.find((a) => a.uid === effectiveUid);
  const selectedName = isStaff ? (selectedAthlete ? memberName(selectedAthlete) : "") : "";

  const { data: templatesData } = useQuery<{ items: WorkoutTemplate[] }>({
    queryKey: ["workout-templates", orgId],
    queryFn: () => apiFetch<{ items: WorkoutTemplate[] }>(`/v1/orgs/${orgId}/workouts/templates`),
    enabled: Boolean(orgId),
  });

  const { data: plansData } = useQuery<{ items: { id: string; name: string }[] }>({
    queryKey: ["training-plans", orgId],
    queryFn: () => apiFetch<{ items: { id: string; name: string }[] }>(`/v1/orgs/${orgId}/plans`),
    enabled: Boolean(orgId),
  });
  const planOf = (w: PlannedWorkout): PlanTag | undefined => {
    if (!w.plan_id || !plansData) return undefined;
    // l'ordre de création donne à chaque plan une couleur stable
    const ids = plansData.items.map((p) => p.id).reverse();
    const i = ids.indexOf(w.plan_id);
    const found = plansData.items.find((p) => p.id === w.plan_id);
    return found ? { name: found.name, color: PLAN_COLORS[i % PLAN_COLORS.length] } : DELETED_PLAN;
  };
  const originOf = (w: PlannedWorkout) => {
    if (w.plan_id) {
      const p = planOf(w);
      return !p ? "plan" : p === DELETED_PLAN ? "plan supprimé" : `plan « ${p.name} »`;
    }
    if (w.template_id) {
      const t = templatesData?.items.find((x) => x.id === w.template_id);
      return t ? `séance type « ${t.name} »` : "séance type supprimée";
    }
    return "ajoutée à la main";
  };

  const { data: cal } = useQuery<CalendarResponse>({
    queryKey: ["calendar", orgId, fromStr, toStr, effectiveUid, groupId],
    queryFn: () => {
      const q = new URLSearchParams({ from: fromStr, to: toStr });
      if (effectiveUid) q.set("uid", effectiveUid);
      if (groupId) q.set("group_id", groupId);
      return apiFetch<CalendarResponse>(`/v1/orgs/${orgId}/calendar?${q.toString()}`);
    },
    enabled: Boolean(orgId) && (!isStaff || Boolean(effectiveUid || groupId)),
  });

  const planned = cal?.planned_workouts ?? [];
  const goals = cal?.goals ?? [];
  const linkedActivityIds = new Set(planned.map((w) => w.activity_id).filter(Boolean));
  const looseActivities = (cal?.activities ?? []).filter(
    (a) => !a.planned_workout_id || !planned.some((w) => w.id === a.planned_workout_id)
  ).filter((a) => !linkedActivityIds.has(a.id));

  const detail = planned.find((w) => w.id === detailId) ?? null;
  const { data: detailActivity } = useQuery<{ rpe?: number | null; feeling?: number | null }>({
    queryKey: ["activity-feedback", orgId, detail?.activity_id],
    queryFn: () => apiFetch(`/v1/orgs/${orgId}/activities/${detail?.activity_id}`),
    enabled: Boolean(orgId && detail?.activity_id),
  });
  const moved = Boolean(detail) && (moveDate !== detail?.date || moveTime !== (detail?.start_time ?? ""));
  const editDurS = (Number(editH) || 0) * 3600 + (Number(editM) || 0) * 60;
  const initEffort = (() => {
    const lvl = effortLevel(detail?.estimated_tss, detail?.estimated_duration_s ?? 0)?.label;
    return lvl === "Facile" ? "easy" : lvl === "Dur" ? "hard" : lvl === "Très dur" ? "very_hard" : "moderate";
  })();
  const canEditDuration = Boolean(detail) && !detail?.template_id;
  const durationChanged =
    canEditDuration &&
    (editDurS !== (detail?.estimated_duration_s ?? 0) || (editDurS > 0 && editEffort !== initEffort));
  const dirty = (moved && Boolean(moveDate)) || pendingStatus !== null || durationChanged;
  const toConfirmCount = isStaff ? planned.filter(needsConfirm).length : 0;
  useEffect(() => {
    if (detail) {
      setMoveDate(detail.date);
      setMoveTime(detail.start_time ?? "");
      setMotif(null);
      setPendingStatus(null);
      const d = detail.estimated_duration_s || 0;
      setEditH(d >= 3600 ? String(Math.floor(d / 3600)) : "");
      setEditM(d > 0 ? String(Math.round((d % 3600) / 60)) : "");
      const lvl = effortLevel(detail.estimated_tss, d)?.label;
      setEditEffort(lvl === "Facile" ? "easy" : lvl === "Dur" ? "hard" : lvl === "Très dur" ? "very_hard" : "moderate");
      setEditAdvanced(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detailId]);
  useEffect(() => {
    setLinkActivityId(null);
  }, [detailId]);

  const { data: commentsData } = useQuery<{ items: WorkoutComment[] }>({
    queryKey: ["workout-comments", orgId, detailId],
    queryFn: () => apiFetch<{ items: WorkoutComment[] }>(`/v1/orgs/${orgId}/workouts/planned/${detailId}/comments`),
    enabled: Boolean(orgId && detailId),
  });

  /* Résumé de la période */
  const plannedSec = planned.reduce((s, w) => s + (w.estimated_duration_s || 0), 0);
  const plannedTss = planned.reduce((s, w) => s + (w.estimated_tss || 0), 0);
  /* Faites : durée réelle des sorties reçues + durée prévue des séances validées à la main par le coach */
  const doneSec =
    (cal?.activities ?? []).reduce((s, a) => s + (a.duration_s || 0), 0) +
    planned
      .filter((w) => w.status === "done" && !w.activity_id)
      .reduce((s, w) => s + (w.estimated_duration_s || 0), 0);
  const donePct = plannedSec > 0 ? Math.min(100, Math.round((doneSec / plannedSec) * 100)) : 0;
  const plannedEffort = effortLevel(plannedTss, plannedSec);

  /* Actions */
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["calendar", orgId] });
    queryClient.invalidateQueries({ queryKey: ["goals", orgId] });
  };
  const errorToast = (fallback: string) => (err: unknown) =>
    notifications.show({ color: "red", message: err instanceof ApiError ? err.detail : fallback });

  const moveMutation = useMutation({
    mutationFn: () =>
      apiFetch(`/v1/orgs/${orgId}/workouts/planned/${detailId}`, {
        method: "PATCH",
        body: JSON.stringify({ date: moveDate, start_time: moveTime || undefined }),
      }),
    onSuccess: () => {
      refresh();
      notifications.show({ color: "teal", message: `Séance déplacée au ${longDate(moveDate)}.` });
      showDate(moveDate);
      setDetailId(null);
    },
    onError: errorToast("Impossible de déplacer la séance."),
  });

  const addDurationS = (Number(addHours) || 0) * 3600 + (Number(addMinutes) || 0) * 60;
  const effortPct = EFFORTS.find((e) => e.value === addEffort)?.pct ?? 80;

  const statusMutation = useMutation({
    mutationFn: ({ status, motif: why }: { status: "planned" | "done" | "missed"; motif?: string | null }) => {
      const base = (detail?.coach_note ?? "")
        .split("\n")
        .filter((l) => !l.startsWith("Motif :"))
        .join("\n")
        .trim();
      const body: Record<string, unknown> = { status };
      if (status === "missed" && why) body.coach_note = `${base ? `${base}\n` : ""}Motif : ${why}`;
      return apiFetch(`/v1/orgs/${orgId}/workouts/planned/${detailId}`, {
        method: "PATCH",
        body: JSON.stringify(body),
      });
    },
    onSuccess: (_r, { status }) => {
      setMotif(null);
      setPendingStatus(null);
      refresh();
      notifications.show({
        color: "teal",
        message:
          status === "done"
            ? "Séance marquée comme faite."
            : status === "missed"
              ? "Séance marquée comme manquée."
              : "Séance remise à « prévue ».",
      });
    },
    onError: errorToast("Impossible de changer le statut."),
  });

  const durationMutation = useMutation({
    mutationFn: () => {
      const pct = EFFORTS.find((e) => e.value === editEffort)?.pct ?? 80;
      return apiFetch(`/v1/orgs/${orgId}/workouts/planned/${detailId}`, {
        method: "PATCH",
        body: JSON.stringify({
          steps:
            editDurS > 0
              ? [{ kind: "active", duration_s: editDurS, target_type: "ftp_pct", target_min: pct, target_max: pct }]
              : [],
        }),
      });
    },
    onSuccess: () => refresh(),
    onError: errorToast("Impossible de modifier la durée."),
  });

  const openPendingGoal = (g: GoalItem) => {
    setListKind(null);
    if (!groupId) setSelectedUid(g.uid);
    showDate(g.date);
    setGoalDetail(g);
  };

  const handleSave = async () => {
    try {
      if (pendingStatus) await statusMutation.mutateAsync({ status: pendingStatus, motif });
      if (durationChanged) await durationMutation.mutateAsync();
      if (moved && moveDate) await moveMutation.mutateAsync();
      else setDetailId(null);
    } catch {
      /* l'erreur est déjà affichée par la mutation */
    }
  };

  const linkMutation = useMutation({
    mutationFn: (activityId: string) =>
      apiFetch(`/v1/orgs/${orgId}/workouts/planned/${detailId}/link-activity?activity_id=${encodeURIComponent(activityId)}`, {
        method: "POST",
      }),
    onSuccess: () => {
      refresh();
      setLinkActivityId(null);
      notifications.show({ color: "teal", message: "Sortie reliée à la séance." });
    },
    onError: errorToast("Impossible de relier la sortie."),
  });

  const createPlannedMutation = useMutation({
    mutationFn: () =>
      apiFetch(`/v1/orgs/${orgId}/workouts/planned`, {
        method: "POST",
        body: JSON.stringify({
          uid: effectiveUid,
          date: addDate,
          start_time: addStartTime || null,
          template_id: addTemplateId || null,
          title: addTitle.trim() || undefined,
          ...(addTemplateId
            ? {}
            : {
                sport: addSport,
                ...(addDurationS > 0
                  ? {
                      steps: [
                        {
                          kind: "active",
                          duration_s: addDurationS,
                          target_type: "ftp_pct",
                          target_min: effortPct,
                          target_max: effortPct,
                        },
                      ],
                    }
                  : {}),
              }),
        }),
      }),
    onSuccess: () => {
      refresh();
      closeAdd();
      setAddTitle("");
      setAddTemplateId(null);
      showDate(addDate);
      notifications.show({ color: "teal", message: `Séance ajoutée le ${longDate(addDate)}.` });
    },
    onError: errorToast("Impossible d'ajouter la séance."),
  });

  const deletePlannedMutation = useMutation({
    mutationFn: (id: string) => apiFetch(`/v1/orgs/${orgId}/workouts/planned/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      refresh();
      setDetailId(null);
      notifications.show({ color: "teal", message: "Séance supprimée." });
    },
    onError: errorToast("Suppression impossible."),
  });

  const createGoalMutation = useMutation({
    mutationFn: () =>
      apiFetch(`/v1/orgs/${orgId}/goals`, {
        method: "POST",
        body: JSON.stringify({
          uid: effectiveUid,
          title: goalTitle.trim(),
          date: goalDate,
          sport: goalSport,
          priority: goalPriority,
          notes: goalNotes.trim() || null,
        }),
      }),
    onSuccess: () => {
      refresh();
      closeGoal();
      setListKind(null);
      setGoalDetail(null);
      setGoalTitle("");
      setGoalNotes("");
      showDate(goalDate);
      notifications.show({ color: "teal", message: "Objectif ajouté." });
    },
    onError: errorToast("Impossible d'ajouter l'objectif."),
  });

  const deleteGoalMutation = useMutation({
    mutationFn: (goalId: string) => apiFetch(`/v1/orgs/${orgId}/goals/${goalId}`, { method: "DELETE" }),
    onSuccess: () => {
      refresh();
      setGoalDetail(null);
      notifications.show({ color: "teal", message: "Objectif supprimé." });
    },
    onError: errorToast("Suppression impossible."),
  });

  const [resStatus, setResStatus] = useState<"achieved" | "partial" | "missed">("achieved");
  const [resText, setResText] = useState("");
  const [resNote, setResNote] = useState("");
  const goalResultMutation = useMutation({
    mutationFn: (goalId: string) =>
      apiFetch(`/v1/orgs/${orgId}/goals/${goalId}/result`, {
        method: "PATCH",
        body: JSON.stringify({
          result_status: resStatus,
          result_text: resText.trim() || null,
          result_note: resNote.trim() || null,
        }),
      }),
    onSuccess: () => {
      refresh();
      queryClient.invalidateQueries({ queryKey: ["goals", orgId] });
      setGoalDetail(null);
      notifications.show({ color: "teal", message: "Résultat enregistré." });
    },
    onError: errorToast("Impossible d'enregistrer le résultat."),
  });

  const postCommentMutation = useMutation({
    mutationFn: () =>
      apiFetch(`/v1/orgs/${orgId}/workouts/planned/${detailId}/comments`, {
        method: "POST",
        body: JSON.stringify({ body: commentBody.trim() }),
      }),
    onSuccess: () => {
      setCommentBody("");
      queryClient.invalidateQueries({ queryKey: ["workout-comments", orgId, detailId] });
      notifications.show({ color: "teal", message: "Message envoyé." });
    },
    onError: errorToast("Envoi impossible."),
  });

  const startLiveMutation = useMutation({
    mutationFn: (w: PlannedWorkout) =>
      apiFetch<{ session: { room_name: string } }>(`/v1/orgs/${orgId}/sessions`, {
        method: "POST",
        body: JSON.stringify({
          title: w.title,
          participant_uids: w.uid ? [w.uid] : [],
          planned_workout_id: w.id,
          scheduled_at: w.start_time ? new Date(`${w.date}T${w.start_time}:00`).toISOString() : undefined,
          duration_s: w.estimated_duration_s || 3600,
        }),
      }),
    onSuccess: (res) => {
      window.open(`/app/live/${encodeURIComponent(res.session.room_name)}`, "_blank", "noopener");
      notifications.show({ color: "cyan", message: "Session en direct créée." });
    },
    onError: errorToast("Impossible de créer la session en direct."),
  });

  const handleExport = async (id: string, format: "fit" | "zwo" | "erg") => {
    const token = auth.currentUser ? await auth.currentUser.getIdToken() : "";
    const res = await fetch(`/api/v1/orgs/${orgId}/workouts/planned/${id}/export?format=${format}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) {
      notifications.show({ color: "red", message: "Échec de l'export de la séance." });
      return;
    }
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = `seance_${id}.${format}`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const openAddFor = (dateStr: string) => {
    setAddDate(dateStr);
    setAddAdvanced(false);
    setAddHours("");
    setAddMinutes("");
    setAddEffort("moderate");
    const mine = selectedAthlete?.sport || planned[0]?.sport;
    setAddSport(mine && SPORTS.some((x) => x.value === mine) ? mine : "cyclisme");
    openAdd();
  };

  const today = todayIso();
  const monthIdx = anchor.getUTCMonth();

  const dayAdd = (dateStr: string) => (
    <ActionIcon
      className="vl-cal-add"
      variant="light"
      size="sm"
      radius="xl"
      aria-label={`Ajouter une séance le ${longDate(dateStr)}`}
      onClick={(e) => {
        e.stopPropagation();
        openAddFor(dateStr);
      }}
    >
      <Plus size={14} />
    </ActionIcon>
  );

  const goalChip = (g: GoalItem) => (
    <Badge
      key={g.id}
      color={PRIORITY_COLOR[g.priority]}
      variant="light"
      leftSection={<Flag size={10} aria-hidden />}
      style={{ cursor: "pointer", maxWidth: "100%" }}
      onClick={(e) => {
        e.stopPropagation();
        setGoalDetail(g);
      }}
    >
      {g.title}
    </Badge>
  );

  const activityCard = (a: CalendarResponse["activities"][number]) => (
    <Paper
      key={a.id}
      withBorder
      radius="md"
      p="xs"
      className="vl-row vl-row-bordered"
      onClick={() => navigate(`/app/activities/${a.id}`)}
      style={{ borderLeft: "4px solid #3ddc97", background: "rgba(61,220,151,0.07)" }}
    >
      <Group gap={6} wrap="nowrap">
        <Check size={14} color="#3ddc97" aria-hidden style={{ flexShrink: 0 }} />
        <Text size="sm" fw={700} lineClamp={2}>
          {a.title}
        </Text>
      </Group>
      <Text size="xs" c="dimmed">
        Séance faite · {fmtDur(a.duration_s)}
      </Text>
    </Paper>
  );

  const noAthlete = isStaff && membersData && athletes.length === 0;
  /* Le coach n'a encore choisi personne : ni période, ni totaux, ni ajout */
  const nobodyChosen = isStaff && !noAthlete && !effectiveUid && !groupId;

  return (
    <Stack gap="md">
      <Group justify="space-between" align="center" wrap="wrap">
        <Title order={2}>{isStaff ? "Calendrier" : "Mon calendrier"}</Title>
        <Group gap="xs" display={nobodyChosen || groupId ? "none" : undefined}>
          <Tooltip label="Une compétition ou une échéance visée (ex : un marathon)" withArrow multiline w={220}>
            <Button
              variant="light"
              color="yellow"
              leftSection={<Flag size={15} />}
              disabled={!effectiveUid}
              onClick={() => {
                setGoalDate(today);
                openGoal();
              }}
            >
              Objectif
            </Button>
          </Tooltip>
          <Tooltip label="Un entraînement à faire un jour précis (ex : footing 45 min)" withArrow multiline w={220}>
            <Button leftSection={<Plus size={16} />} disabled={!effectiveUid} onClick={() => openAddFor(today)}>
              Séance
            </Button>
          </Tooltip>
        </Group>
      </Group>

      <Paper withBorder radius="md" p="sm">
        <Group justify="space-between" wrap="wrap" gap="sm">
          {isStaff ? (
            <Group gap="sm" wrap="wrap">
              <Avatar radius="xl" color="blue" size={40}>
                {initials(selectedName)}
              </Avatar>
              <div>
                <Text size="xs" fw={700} tt="uppercase" mb={4} style={{ letterSpacing: "0.06em", color: "var(--vl-cyan)" }}>
                  Calendrier de
                </Text>
                <Select
                  size="sm"
                  w={240}
                  aria-label="Choisir le sportif"
                  searchable
                  allowDeselect={false}
                  placeholder="Choisir un sportif"
                  value={effectiveUid || null}
                  onChange={(v) => {
                    if (v) setSelectedUid(v);
                  }}
                  data={athletes.map((m) => ({ value: m.uid, label: memberName(m) }))}
                />
              </div>
              {groups.length > 0 && (
                <div>
                  <Text size="xs" fw={700} tt="uppercase" mb={4} style={{ letterSpacing: "0.06em", color: "var(--vl-cyan)" }}>
                    Ou d&apos;un groupe
                  </Text>
                  <Select
                    size="sm"
                    w={200}
                    aria-label="Choisir le groupe"
                    searchable
                    allowDeselect={false}
                    placeholder="Choisir un groupe"
                    value={groupId || null}
                    onChange={(v) => {
                      if (v) chooseGroup(v);
                    }}
                    data={groups.map((g) => ({ value: g.id, label: g.name }))}
                  />
                </div>
              )}
            </Group>
          ) : (
            <Text fw={600}>Votre planning d&apos;entraînement</Text>
          )}
          <Group gap="xs" wrap="wrap" display={nobodyChosen ? "none" : undefined}>
            <SegmentedControl
              display={groupId ? "none" : undefined}
              size="xs"
              value={view}
              onChange={(v) => changeView(v as "week" | "month")}
              data={[
                { value: "week", label: "Semaine" },
                { value: "month", label: "Mois" },
              ]}
            />
            <ActionIcon aria-label="Période précédente" variant="default" size="lg" onClick={() => shift(-1)}>
              <ChevronLeft size={16} />
            </ActionIcon>
            <Button variant="default" onClick={goToday}>
              Aujourd&apos;hui
            </Button>
            <ActionIcon aria-label="Période suivante" variant="default" size="lg" onClick={() => shift(1)}>
              <ChevronRight size={16} />
            </ActionIcon>
          </Group>
        </Group>
      </Paper>

      {nobodyChosen ? (
        <Paper withBorder radius="md" p="xl">
          <Stack align="center" gap={6}>
            <ThemeIcon variant="light" size={48} radius="xl">
              <CalendarDays size={24} />
            </ThemeIcon>
            <Text fw={700} ta="center">
              Choisissez un sportif ou un groupe pour afficher le calendrier
            </Text>
          </Stack>
        </Paper>
      ) : (
      <Paper withBorder radius="md" p="md">
        <Stack gap="md">
      <Group justify="space-between" align="center" wrap="wrap">
        <Text fw={700} size="lg" tt="capitalize">
          {periodLabel}
        </Text>
        {cal && plannedSec + doneSec > 0 && (
          <Group gap="sm" wrap="nowrap" style={{ minWidth: 260 }}>
            <div style={{ flex: 1, minWidth: 140 }}>
              <Group justify="space-between" mb={2}>
                <Text size="xs" c="dimmed">
                  {view === "week" ? "Cette semaine" : "Ce mois-ci"} : {fmtDur(doneSec)} faites sur {fmtDur(plannedSec)} prévues
                </Text>
                {plannedEffort && (
                  <Tooltip
                    withArrow
                    multiline
                    w={230}
                    label={`Difficulté moyenne des séances planifiées ${view === "week" ? "cette semaine" : "ce mois-ci"}.`}
                  >
                    <Text size="xs" c="dimmed" style={{ cursor: "help" }}>
                      Difficulté prévue :{" "}
                      <Text span fw={700} c={plannedEffort.color} inherit>
                        {plannedEffort.label}
                      </Text>
                    </Text>
                  </Tooltip>
                )}
              </Group>
              <Progress value={donePct} size="sm" radius="xl" color="teal" />
            </div>
          </Group>
        )}
      </Group>

      {toConfirmCount > 0 && (
        <Paper withBorder radius="md" p="sm" style={{ borderColor: "#fab005", background: "rgba(250,176,5,0.08)" }}>
        <Group justify="space-between" wrap="wrap" gap="xs">
          <Text size="sm">
            <b>Séances :</b> {toConfirmCount} séance{toConfirmCount > 1 ? "s" : ""} passée{toConfirmCount > 1 ? "s" : ""} à
            confirmer sur cette période
          </Text>
          <Button
            size="compact-md"
            variant="light"
            color="yellow"
            onClick={() => setListKind("workouts")}
          >
            Confirmer
          </Button>
        </Group>
        </Paper>
      )}

      {pendingGoals.length > 0 && (
        <Paper withBorder radius="md" p="sm" style={{ borderColor: "#fab005", background: "rgba(250,176,5,0.08)" }}>
        <Group justify="space-between" wrap="wrap" gap="xs">
          <Text size="sm">
            <b>Objectifs :</b> {pendingGoals.length} objectif{pendingGoals.length > 1 ? "s" : ""} passé
            {pendingGoals.length > 1 ? "s" : ""} sans résultat
            {pendingGoals.length <= 3
              ? ` (${pendingGoals
                  .map((g) => {
                    const m = athletes.find((a) => a.uid === g.uid);
                    return `${g.title}${m ? ` · ${memberName(m)}` : ""}`;
                  })
                  .join(", ")})`
              : ""}
          </Text>
          <Button
            size="compact-md"
            variant="light"
            color="yellow"
            onClick={() => setListKind("goals")}
          >
            Renseigner
          </Button>
        </Group>
        </Paper>
      )}

      {noAthlete ? (
        <Paper withBorder radius="md" p="xl">
          <Stack align="center" gap={6}>
            <ThemeIcon variant="light" size={48} radius="xl">
              <Flag size={24} />
            </ThemeIcon>
            <Text fw={700}>Aucun sportif pour le moment</Text>
            <Text size="sm" c="dimmed" ta="center" maw={380}>
              Invitez un sportif depuis la page Invitations : vous pourrez ensuite planifier ses séances ici.
            </Text>
          </Stack>
        </Paper>
      ) : groupId ? (
        groupAthletes.length === 0 ? (
          <Text size="sm" c="dimmed" ta="center" py="xl">
            Aucun sportif dans ce groupe. Ajoutez-en depuis la page Groupes.
          </Text>
        ) : (
          <div className="vl-cal-group">
            <div />
            {days.map((d) => (
              <Text key={d} size="sm" fw={700} tt="capitalize" ta="center" c={d === today ? "blue" : undefined}>
                {shortDay(d)}
              </Text>
            ))}
            {groupAthletes.map((a) => (
              <Fragment key={a.uid}>
                <Button
                  className="vl-cal-who"
                  variant="subtle"
                  justify="flex-start"
                  px={6}
                  h="auto"
                  mih={56}
                  title="Voir son calendrier"
                  onClick={() => setSelectedUid(a.uid)}
                >
                  <Text size="sm" fw={700} ta="left" style={{ whiteSpace: "normal" }}>
                    {memberName(a)}
                  </Text>
                </Button>
                {days.map((d) => (
                  <Paper
                    key={d}
                    withBorder
                    radius="md"
                    p={4}
                    style={{
                      background: d === today ? "rgba(24,171,248,0.07)" : "var(--vl-bg-2, #0f1318)",
                      borderColor: d === today ? "#18abf8" : undefined,
                    }}
                  >
                    <Stack gap={4}>
                      {goals.filter((g) => g.uid === a.uid && g.date === d).map(goalChip)}
                      {planned
                        .filter((w) => w.uid === a.uid && w.date === d)
                        .sort((x, y) => (x.start_time ?? "99:99").localeCompare(y.start_time ?? "99:99"))
                        .map((w) => (
                          <WorkoutCard key={w.id} w={w} plan={planOf(w)} onOpen={(x) => setDetailId(x.id)} />
                        ))}
                      {looseActivities.filter((x) => x.uid === a.uid && x.date === d).map(activityCard)}
                    </Stack>
                  </Paper>
                ))}
              </Fragment>
            ))}
          </div>
        )
      ) : view === "week" ? (
        <div className="vl-cal-week">
          {days.map((d) => {
            const isToday = d === today;
            const dayWorkouts = planned
              .filter((w) => w.date === d)
              .sort((a, b) => (a.start_time ?? "99:99").localeCompare(b.start_time ?? "99:99"));
            const dayActs = looseActivities.filter((a) => a.date === d);
            const dayGoals = goals.filter((g) => g.date === d);
            return (
              <Paper
                key={d}
                withBorder
                radius="md"
                p="xs"
                className="vl-cal-cell"
                style={{
                  background: isToday ? "rgba(24,171,248,0.07)" : "var(--vl-bg-2, #0f1318)",
                  borderColor: isToday ? "#18abf8" : undefined,
                  opacity: d < today && !isToday ? 0.8 : 1,
                  minHeight: 200,
                }}
              >
                <Group justify="space-between" mb={6} wrap="nowrap">
                  <Text size="sm" fw={700} tt="capitalize" c={isToday ? "blue" : undefined}>
                    {shortDay(d)}
                    {isToday && (
                      <Text span size="xs" fw={600} ml={6}>
                        aujourd&apos;hui
                      </Text>
                    )}
                  </Text>
                  {dayAdd(d)}
                </Group>
                <Stack gap={6}>
                  {dayGoals.map(goalChip)}
                  {dayWorkouts.map((w) => (
                    <WorkoutCard key={w.id} w={w} plan={planOf(w)} onOpen={(x) => setDetailId(x.id)} />
                  ))}
                  {dayActs.map(activityCard)}
                  {dayWorkouts.length + dayActs.length + dayGoals.length === 0 && (
                    <Text size="xs" c="dimmed" ta="center" mt="md">
                      Repos
                    </Text>
                  )}
                </Stack>
              </Paper>
            );
          })}
        </div>
      ) : (
        <div>
          <div className="vl-cal-month vl-cal-head">
            {["Lun.", "Mar.", "Mer.", "Jeu.", "Ven.", "Sam.", "Dim."].map((n) => (
              <Text key={n} size="xs" fw={700} c="dimmed" ta="center">
                {n}
              </Text>
            ))}
          </div>
          <div className="vl-cal-month">
            {days.map((d) => {
              const isToday = d === today;
              const inMonth = fromIso(d).getUTCMonth() === monthIdx;
              const items = [
                ...goals.filter((g) => g.date === d).map((g) => ({ kind: "goal" as const, g })),
                ...planned
                  .filter((w) => w.date === d)
                  .sort((a, b) => (a.start_time ?? "99:99").localeCompare(b.start_time ?? "99:99"))
                  .map((w) => ({ kind: "workout" as const, w })),
                ...looseActivities.filter((a) => a.date === d).map((a) => ({ kind: "activity" as const, a })),
              ];
              return (
                <Paper
                  key={d}
                  withBorder
                  radius="sm"
                  p={6}
                  className="vl-cal-cell"
                  style={{
                    minHeight: 104,
                    background: isToday ? "rgba(24,171,248,0.08)" : "var(--vl-bg-2, #0f1318)",
                    borderColor: isToday ? "#18abf8" : undefined,
                    opacity: inMonth ? 1 : 0.4,
                  }}
                >
                  <Group justify="space-between" mb={4} wrap="nowrap">
                    <Text size="xs" fw={isToday ? 800 : 600} c={isToday ? "blue" : "dimmed"}>
                      {fromIso(d).getUTCDate()}
                    </Text>
                    {dayAdd(d)}
                  </Group>
                  <Stack gap={3}>
                    {items.slice(0, 3).map((it) => {
                      if (it.kind === "goal") return goalChip(it.g);
                      if (it.kind === "activity") {
                        return (
                          <Group
                            key={it.a.id}
                            gap={5}
                            wrap="nowrap"
                            className="vl-row"
                            px={4}
                            onClick={() => navigate(`/app/activities/${it.a.id}`)}
                          >
                            <Check size={11} color="#3ddc97" aria-hidden style={{ flexShrink: 0 }} />
                            <Text size="xs" truncate>
                              {it.a.title}
                            </Text>
                          </Group>
                        );
                      }
                      const v = sportVisual(it.w.sport);
                      const st = statusOf(it.w);
                      return (
                        <Group
                          key={it.w.id}
                          gap={5}
                          wrap="nowrap"
                          className="vl-row"
                          px={4}
                          onClick={() => setDetailId(it.w.id)}
                          title={it.w.title}
                        >
                          <span
                            style={{
                              width: 8,
                              height: 8,
                              borderRadius: "50%",
                              flexShrink: 0,
                              background: st?.color === "teal" ? "#3ddc97" : st?.color === "red" ? "#fa5252" : st?.color === "yellow" ? "#fab005" : v.color,
                            }}
                          />
                          <Text size="xs" truncate>
                            {it.w.title}
                          </Text>
                          {planOf(it.w) && (
                            <span title={planOf(it.w)!.name} style={{ marginLeft: "auto", display: "inline-flex", flexShrink: 0 }}>
                              <Layers size={11} aria-label={`Plan : ${planOf(it.w)!.name}`} color={planOf(it.w)!.color} />
                            </span>
                          )}
                        </Group>
                      );
                    })}
                    {items.length > 3 && (
                      <Text size="xs" c="dimmed" px={4}>
                        + {items.length - 3} autre{items.length - 3 > 1 ? "s" : ""}
                      </Text>
                    )}
                  </Stack>
                </Paper>
              );
            })}
          </div>
        </div>
      )}
        </Stack>
      </Paper>
      )}

      {/* Détail d'une séance */}
      <Modal opened={Boolean(detail)} onClose={() => setDetailId(null)} title={detail ? [detail.title, groupId && nameOf(detail.uid)].filter(Boolean).join(" · ") : ""} size="md">
        {detail && (
          <Stack gap="sm">
            <Group gap="xs" wrap="wrap">
              <Badge
                variant="light"
                style={{ color: sportVisual(detail.sport).color }}
                leftSection={(() => {
                  const V = sportVisual(detail.sport).icon;
                  return <V size={13} aria-hidden />;
                })()}
              >
                {formatSportLabel(detail.sport)}
              </Badge>
              {statusOf(detail) && (
                <Badge variant="light" color={statusOf(detail)!.color}>
                  {statusOf(detail)!.label}
                </Badge>
              )}
              <Text size="sm" c="dimmed" tt="capitalize">
                {longDate(detail.date)}
                {detail.start_time ? ` · ${detail.start_time}` : ""}
              </Text>
            </Group>
            <Group gap={6} wrap="nowrap">
              {detail.plan_id && <Layers size={14} aria-hidden color={planOf(detail)?.color} />}
              <Text size="xs" c="dimmed">
                Origine : {originOf(detail)}
              </Text>
            </Group>
            {detail.estimated_duration_s > 0 && (
              <Text size="sm">
                {fmtDur(detail.estimated_duration_s)}
                {(() => {
                  const e = sessionEffort(detail.blocks);
                  return e ? (
                    <Text span fw={700} c={e.color}>
                      {" "}
                      · Effort {e.label.toLowerCase()}
                    </Text>
                  ) : null;
                })()}
              </Text>
            )}
            {detail.blocks.length > 0 && (
              <div>
                <Text size="sm" fw={600} mb={6}>
                  Déroulé de la séance
                </Text>
                <WorkoutIntensityBar blocks={detail.blocks} height={28} />
                <Text size="xs" c="dimmed" mt={4}>
                  Chaque barre est un morceau de la séance : plus elle est haute et chaude, plus c&apos;est dur.
                </Text>
                <Stack gap={2} mt={6}>
                  {summarizeBlocks(detail.blocks).map((line, i) => (
                    <Text key={i} size="sm">
                      • {line}
                    </Text>
                  ))}
                </Stack>
              </div>
            )}
            {detail.description && (
              <Text size="sm" c="dimmed">
                {detail.description}
              </Text>
            )}
            <Paper withBorder radius="md" p="sm" style={{ background: "rgba(255,255,255,0.02)" }}>
              <Stack gap={6}>
                <Text size="sm" fw={600}>
                  Où en est cette séance ?
                </Text>
                {(() => {
                  const linked = (cal?.activities ?? []).find((a) => a.id === detail.activity_id);
                  if (detail.activity_id) {
                    return (
                      <>
                        <Text size="sm" c="dimmed">
                          {STATUS[detail.status]?.label ?? "Faite"} : une sortie{linked ? ` de ${fmtDur(linked.duration_s)}` : ""} a
                          été reçue ce jour-là (enregistrée par le mobile ou importée depuis une montre ou une appli de
                          sport).
                        </Text>
                        <Button
                          variant="light"
                          color="teal"
                          size="compact-md"
                          leftSection={<Check size={14} />}
                          style={{ alignSelf: "flex-start" }}
                          onClick={() => navigate(`/app/activities/${detail.activity_id}`)}
                        >
                          Voir la sortie
                        </Button>
                      </>
                    );
                  }
                  if (detail.status === "done") {
                    return (
                      <Text size="sm" c="dimmed">
                        Validée par le coach : aucune sortie n&apos;a été reçue, la séance a été marquée comme faite à la
                        main.
                      </Text>
                    );
                  }
                  if (needsConfirm(detail)) {
                    return (
                      <Text size="sm" c="dimmed">
                        Cette séance est passée et aucune sortie n&apos;a été reçue. {isStaff ? "Indiquez si elle a bien eu lieu (par exemple un coaching en direct sans enregistrement)." : "Votre coach va confirmer si elle a eu lieu."}
                      </Text>
                    );
                  }
                  return (
                    <Text size="sm" c="dimmed">
                      {detail.status === "missed" ? `Manquée${motifOf(detail) ? ` (${motifOf(detail)})` : ""} pour l'instant. ` : ""}
                      Elle passera en « Faite » dès qu&apos;une sortie sera reçue ce jour-là : enregistrée par le mobile,
                      ou importée depuis une montre ou une appli de sport.
                    </Text>
                  );
                })()}

                {detail.activity_id && (detailActivity?.rpe != null || detailActivity?.feeling != null) && (
                  <Text size="sm">
                    Ressenti du sportif :{" "}
                    {detailActivity?.rpe != null && <b>effort {detailActivity.rpe}/10</b>}
                    {detailActivity?.rpe != null && detailActivity?.feeling != null && " · "}
                    {detailActivity?.feeling != null && <b>forme {detailActivity.feeling}/5</b>}
                  </Text>
                )}

                {isStaff && !detail.activity_id && (
                  <>
                    {looseActivities.some((a) => a.uid === detail.uid) && (
                      <Group align="flex-end" gap="xs" wrap="nowrap">
                        <Select
                          label="Elle a été faite un autre jour ?"
                          placeholder="Choisir l'entraînement enregistré"
                          style={{ flex: 1 }}
                          value={linkActivityId}
                          onChange={setLinkActivityId}
                          data={looseActivities.filter((a) => a.uid === detail.uid).map((a) => ({
                            value: a.id,
                            label: `${a.title} · ${shortDay(a.date)} · ${fmtDur(a.duration_s)}`,
                          }))}
                        />
                        <Button
                          variant="light"
                          disabled={!linkActivityId}
                          loading={linkMutation.isPending}
                          onClick={() => linkActivityId && linkMutation.mutate(linkActivityId)}
                        >
                          Relier
                        </Button>
                      </Group>
                    )}
                    {pendingStatus === "missed" && (
                      <Select
                        label="Si elle n'a pas eu lieu, pourquoi ?"
                        placeholder="Motif (facultatif)"
                        clearable
                        value={motif}
                        onChange={setMotif}
                        data={MOTIFS}
                      />
                    )}
                    <Group gap="xs">
                      {detail.status !== "done" && (
                        <Button
                          size="compact-md"
                          variant={pendingStatus === "done" ? "filled" : "light"}
                          color="teal"
                          onClick={() => setPendingStatus(pendingStatus === "done" ? null : "done")}
                        >
                          Elle a eu lieu
                        </Button>
                      )}
                      {detail.status !== "missed" && detail.status !== "done" && (
                        <Button
                          size="compact-md"
                          variant={pendingStatus === "missed" ? "filled" : "light"}
                          color="red"
                          onClick={() => setPendingStatus(pendingStatus === "missed" ? null : "missed")}
                        >
                          Elle n'a pas eu lieu
                        </Button>
                      )}
                      {(detail.status === "done" || detail.status === "missed") && (
                        <Button
                          size="compact-md"
                          variant={pendingStatus === "planned" ? "filled" : "subtle"}
                          color="gray"
                          onClick={() => setPendingStatus(pendingStatus === "planned" ? null : "planned")}
                        >
                          Remettre à « prévue »
                        </Button>
                      )}
                    </Group>
                  </>
                )}
              </Stack>
            </Paper>

            {isStaff && (
              <>
                <Divider label="Changer le jour ou l'heure" labelPosition="left" />
                <Group align="flex-end" gap="xs" wrap="nowrap">
                  <TextInput
                    label="Jour"
                    type="date"
                    style={{ flex: 1 }}
                    value={moveDate}
                    onChange={(e) => setMoveDate(e.currentTarget.value)}
                  />
                  <TextInput
                    label="Heure"
                    type="time"
                    w={110}
                    value={moveTime}
                    onChange={(e) => setMoveTime(e.currentTarget.value)}
                  />
                </Group>
                {canEditDuration && (
                  <div>
                    <Button
                      variant="subtle"
                      color="gray"
                      size="compact-sm"
                      onClick={() => setEditAdvanced((o) => !o)}
                      rightSection={editAdvanced ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                    >
                      Options avancées
                    </Button>
                    <Collapse in={editAdvanced}>
                      <Stack gap="sm" mt="xs">
                        <Input.Wrapper
                          label="Durée"
                          description="À corriger si la séance a duré plus ou moins longtemps que prévu."
                        >
                          <Group gap="xs" wrap="nowrap" mt={6}>
                            <TextInput
                              w={84}
                              inputMode="numeric"
                              placeholder="0"
                              rightSection={<Text size="xs" c="dimmed">h</Text>}
                              value={editH}
                              onChange={(e) => setEditH(e.currentTarget.value.replace(/\D/g, "").slice(0, 2))}
                            />
                            <TextInput
                              w={96}
                              inputMode="numeric"
                              placeholder="45"
                              rightSection={<Text size="xs" c="dimmed">min</Text>}
                              value={editM}
                              onChange={(e) => setEditM(e.currentTarget.value.replace(/\D/g, "").slice(0, 2))}
                            />
                          </Group>
                        </Input.Wrapper>
                        {editDurS > 0 && (
                          <Input.Wrapper label="Difficulté">
                            <SegmentedControl
                              mt={6}
                              fullWidth
                              size="xs"
                              value={editEffort}
                              onChange={setEditEffort}
                              data={EFFORTS.map((e) => ({ value: e.value, label: e.label }))}
                            />
                          </Input.Wrapper>
                        )}
                      </Stack>
                    </Collapse>
                  </div>
                )}
              </>
            )}

            <Divider label="Discussion" labelPosition="left" />
            <ScrollArea.Autosize mah={180}>
              <Stack gap="xs">
                {(commentsData?.items ?? []).length === 0 ? (
                  <Text size="xs" c="dimmed">
                    Aucun message pour cette séance.
                  </Text>
                ) : (
                  (commentsData?.items ?? []).map((c) => (
                    <Paper key={c.id} withBorder p="xs" radius="sm">
                      <Group justify="space-between" mb={2}>
                        <Text size="xs" fw={700}>
                          {c.author_name}
                        </Text>
                        <Text size="xs" c="dimmed">
                          {new Date(c.created_at).toLocaleString("fr-FR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}
                        </Text>
                      </Group>
                      <Text size="sm">{c.body}</Text>
                    </Paper>
                  ))
                )}
              </Stack>
            </ScrollArea.Autosize>
            {isWorkoutPast(detail) ? (
              <Text size="xs" c="dimmed" fs="italic">
                Séance passée : la discussion est en lecture seule.
              </Text>
            ) : (
              <Group align="flex-end" gap="xs" wrap="nowrap">
                <Textarea
                  style={{ flex: 1 }}
                  placeholder="Écris un message ou une consigne…"
                  minRows={2}
                  value={commentBody}
                  onChange={(e) => setCommentBody(e.currentTarget.value)}
                />
                <Button
                  loading={postCommentMutation.isPending}
                  disabled={!commentBody.trim()}
                  onClick={() => postCommentMutation.mutate()}
                >
                  Envoyer
                </Button>
              </Group>
            )}

            <Group justify="space-between" mt={4}>
              <Button
                color="red"
                variant="light"
                leftSection={<Trash2 size={15} />}
                onClick={() =>
                  confirmAction({
                    title: "Supprimer cette séance",
                    message: "Elle sera retirée du calendrier.",
                    confirmLabel: "Supprimer la séance",
                    onConfirm: () => deletePlannedMutation.mutate(detail.id),
                  })
                }
              >
                Supprimer
              </Button>
              <Group gap="xs">
                <Menu withinPortal position="bottom-end">
                  <Menu.Target>
                    <Button variant="light" leftSection={<Download size={15} />}>
                      Exporter
                    </Button>
                  </Menu.Target>
                  <Menu.Dropdown>
                    <Menu.Item onClick={() => handleExport(detail.id, "fit")}>Montre Garmin (.fit)</Menu.Item>
                    <Menu.Item onClick={() => handleExport(detail.id, "zwo")}>Zwift (.zwo)</Menu.Item>
                    <Menu.Item onClick={() => handleExport(detail.id, "erg")}>Home-trainer (.erg)</Menu.Item>
                  </Menu.Dropdown>
                </Menu>
                {isStaff && (
                  <Button
                    variant={dirty ? "filled" : "default"}
                    loading={moveMutation.isPending || statusMutation.isPending || durationMutation.isPending}
                    disabled={!dirty}
                    onClick={() => void handleSave()}
                  >
                    Enregistrer
                  </Button>
                )}
                {isStaff && detail.status !== "done" && !isWorkoutPast(detail) && (
                  <Button
                    leftSection={<Video size={15} />}
                    loading={startLiveMutation.isPending}
                    onClick={() => startLiveMutation.mutate(detail)}
                  >
                    Démarrer en direct
                  </Button>
                )}
              </Group>
            </Group>
          </Stack>
        )}
      </Modal>

      {/* Ajouter une séance */}
      <Modal opened={addOpened} onClose={closeAdd} title={`Ajouter une séance · ${longDate(addDate)}`} size="sm">
        <Stack gap="sm">
          {selectedName && (
            <Text size="sm" c="dimmed" mt={-4}>
              Pour {selectedName}
            </Text>
          )}
          <Select
            label="Séance type (optionnel)"
            placeholder="Choisir dans ta bibliothèque"
            clearable
            searchable
            value={addTemplateId}
            onChange={setAddTemplateId}
            data={(templatesData?.items ?? []).map((t) => ({
              value: t.id,
              label: `${t.name} · ${fmtDur(t.estimated_duration_s)}`,
            }))}
          />
          {!addTemplateId && (
            <TextInput
              label="Nom de la séance"
              placeholder="Ex : Sortie longue"
              value={addTitle}
              onChange={(e) => setAddTitle(e.currentTarget.value)}
            />
          )}
          <Group grow>
            <TextInput label="Jour" type="date" value={addDate} onChange={(e) => setAddDate(e.currentTarget.value)} />
            <TextInput
              label="Heure"
              type="time"
              value={addStartTime}
              onChange={(e) => setAddStartTime(e.currentTarget.value)}
            />
          </Group>
          {!addTemplateId && (
            <div>
              <Button
                variant="subtle"
                color="gray"
                size="compact-sm"
                onClick={() => setAddAdvanced((o) => !o)}
                rightSection={addAdvanced ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
              >
                Options avancées
              </Button>
              <Collapse in={addAdvanced}>
                <Stack gap="sm" mt="xs">
                  <Select
                    label="Sport"
                    searchable
                    allowDeselect={false}
                    value={addSport}
                    onChange={(v) => v && setAddSport(v)}
                    data={SPORTS}
                  />
                  <Input.Wrapper label="Durée prévue" description="Facultatif : sans durée, pas d'estimation d'effort.">
                    <Group gap="xs" wrap="nowrap" mt={6}>
                      <TextInput
                        w={84}
                        inputMode="numeric"
                        placeholder="0"
                        rightSection={<Text size="xs" c="dimmed">h</Text>}
                        value={addHours}
                        onChange={(e) => setAddHours(e.currentTarget.value.replace(/\D/g, "").slice(0, 2))}
                      />
                      <TextInput
                        w={96}
                        inputMode="numeric"
                        placeholder="45"
                        rightSection={<Text size="xs" c="dimmed">min</Text>}
                        value={addMinutes}
                        onChange={(e) => setAddMinutes(e.currentTarget.value.replace(/\D/g, "").slice(0, 2))}
                      />
                    </Group>
                  </Input.Wrapper>
                  {addDurationS > 0 && (
                    <Input.Wrapper label="Difficulté">
                      <SegmentedControl
                        mt={6}
                        fullWidth
                        size="xs"
                        value={addEffort}
                        onChange={setAddEffort}
                        data={EFFORTS.map((e) => ({ value: e.value, label: e.label }))}
                      />
                    </Input.Wrapper>
                  )}
                </Stack>
              </Collapse>
            </div>
          )}
          <Group justify="flex-end" mt={4}>
            <Button variant="default" onClick={closeAdd}>
              Annuler
            </Button>
            <Button
              loading={createPlannedMutation.isPending}
              disabled={!addDate || (!addTemplateId && !addTitle.trim())}
              onClick={() => createPlannedMutation.mutate()}
            >
              Ajouter
            </Button>
          </Group>
        </Stack>
      </Modal>

      {/* Ajouter un objectif */}
      <Modal opened={goalOpened} onClose={closeGoal} title="Ajouter un objectif" size="sm">
        <Stack gap="sm">
          {selectedName && (
            <Text size="sm" c="dimmed" mt={-4}>
              Pour {selectedName}
            </Text>
          )}
          <TextInput
            label="Nom"
            placeholder="Ex : Marathon de Paris"
            value={goalTitle}
            onChange={(e) => setGoalTitle(e.currentTarget.value)}
            required
          />
          <Group grow>
            <TextInput label="Jour" type="date" value={goalDate} onChange={(e) => setGoalDate(e.currentTarget.value)} required />
            <Select
              label="Importance"
              allowDeselect={false}
              value={goalPriority}
              onChange={(v) => setGoalPriority((v as "A" | "B" | "C") || "A")}
              data={[
                { value: "A", label: "Principal" },
                { value: "B", label: "Secondaire" },
                { value: "C", label: "Pour s'entraîner" },
              ]}
            />
          </Group>
          <Select
            label="Sport"
            searchable
            value={goalSport}
            onChange={(v) => v && setGoalSport(v)}
            data={SPORTS}
          />
          <Textarea label="Notes (optionnel)" minRows={2} value={goalNotes} onChange={(e) => setGoalNotes(e.currentTarget.value)} />
          <Group justify="flex-end" mt={4}>
            <Button variant="default" onClick={closeGoal}>
              Annuler
            </Button>
            <Button
              color="yellow"
              loading={createGoalMutation.isPending}
              disabled={!goalTitle.trim() || !goalDate || !effectiveUid}
              onClick={() => createGoalMutation.mutate()}
            >
              Enregistrer
            </Button>
          </Group>
        </Stack>
      </Modal>

      {/* Liste de ce qui reste à traiter */}
      <Modal
        opened={listKind !== null}
        onClose={() => setListKind(null)}
        title={listKind === "workouts" ? "Séances à confirmer" : "Objectifs à renseigner"}
        size="md"
      >
        <Stack gap="xs">
          <Text size="sm" c="dimmed">
            {listKind === "workouts"
              ? "Choisissez une séance pour indiquer si elle a bien eu lieu."
              : "Choisissez un objectif pour indiquer comment il s'est passé."}
          </Text>
          {listKind === "workouts"
            ? planned.filter(needsConfirm).map((w) => (
                <Paper
                  key={w.id}
                  withBorder
                  p="xs"
                  className="vl-row vl-row-bordered"
                  role="button"
                  tabIndex={0}
                  onClick={() => {
                    setListKind(null);
                    setDetailId(w.id);
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      setListKind(null);
                      setDetailId(w.id);
                    }
                  }}
                >
                  <Group justify="space-between" wrap="nowrap">
                    <div style={{ minWidth: 0 }}>
                      <Text size="sm" fw={600} truncate>
                        {w.title}
                      </Text>
                      <Text size="xs" c="dimmed" tt="capitalize">
                        {groupId ? `${nameOf(w.uid)} · ` : ""}
                        {longDate(w.date)}
                        {w.start_time ? ` · ${w.start_time}` : ""}
                      </Text>
                    </div>
                    <ChevronRight size={16} aria-hidden />
                  </Group>
                </Paper>
              ))
            : pendingGoals.map((g) => {
                const m = athletes.find((a) => a.uid === g.uid);
                return (
                <Paper
                  key={g.id}
                  withBorder
                  p="xs"
                  className="vl-row vl-row-bordered"
                  role="button"
                  tabIndex={0}
                  onClick={() => openPendingGoal(g)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") openPendingGoal(g);
                  }}
                >
                  <Group justify="space-between" wrap="nowrap">
                    <div style={{ minWidth: 0 }}>
                      <Text size="sm" fw={600} truncate>
                        {g.title}
                      </Text>
                      <Text size="xs" c="dimmed" tt="capitalize">
                        {m ? `${memberName(m)} · ` : ""}
                        {longDate(g.date)}
                      </Text>
                    </div>
                    <ChevronRight size={16} aria-hidden />
                  </Group>
                </Paper>
                );
              })}
        </Stack>
      </Modal>

      {/* Détail d'un objectif */}
      <Modal opened={Boolean(goalDetail)} onClose={() => setGoalDetail(null)} title={goalDetail?.title ?? ""} size="sm">
        {goalDetail && (
          <Stack gap="sm">
            <Group gap="xs">
              <Badge color={PRIORITY_COLOR[goalDetail.priority]} variant="light" leftSection={<Flag size={11} />}>
                {PRIORITY_LABEL[goalDetail.priority]}
              </Badge>
              <Text size="sm" c="dimmed" tt="capitalize">
                {longDate(goalDetail.date)} · {formatSportLabel(goalDetail.sport)}
              </Text>
            </Group>
            {goalDetail.notes && <Text size="sm">{goalDetail.notes}</Text>}
            {goalDetail.result_status ? (
              <Paper withBorder radius="md" p="sm">
                <Stack gap={4}>
                  <Badge
                    variant="light"
                    style={{ alignSelf: "flex-start" }}
                    color={goalDetail.result_status === "achieved" ? "teal" : goalDetail.result_status === "partial" ? "orange" : "red"}
                  >
                    {goalDetail.result_status === "achieved" ? "Atteint" : goalDetail.result_status === "partial" ? "En partie" : "Raté"}
                  </Badge>
                  {goalDetail.result_text && <Text size="sm" fw={600}>Résultat : {goalDetail.result_text}</Text>}
                  {goalDetail.result_note && <Text size="sm" c="dimmed">{goalDetail.result_note}</Text>}
                  {isStaff && (
                    <Text size="sm" c="dimmed" mt={4}>
                      Et la suite ? Fixe un nouvel objectif depuis le calendrier pour relancer la préparation.
                    </Text>
                  )}
                </Stack>
              </Paper>
            ) : (
              goalDetail.date <= todayIso() &&
              isStaff && (
                <Paper withBorder radius="md" p="sm">
                  <Stack gap="xs">
                    <Text size="sm" fw={600}>
                      Comment ça s&apos;est passé ?
                    </Text>
                    <SegmentedControl
                      size="xs"
                      fullWidth
                      value={resStatus}
                      onChange={(v) => setResStatus(v as "achieved" | "partial" | "missed")}
                      data={[
                        { value: "achieved", label: "Atteint" },
                        { value: "partial", label: "En partie" },
                        { value: "missed", label: "Raté" },
                      ]}
                    />
                    <TextInput
                      label="Résultat (facultatif)"
                      placeholder="Ex. 52:10, 12e place"
                      value={resText}
                      onChange={(e) => setResText(e.currentTarget.value)}
                      maxLength={160}
                    />
                    <Textarea
                      label="Note (facultatif)"
                      autosize
                      minRows={2}
                      value={resNote}
                      onChange={(e) => setResNote(e.currentTarget.value)}
                    />
                    <Button
                      style={{ alignSelf: "flex-end" }}
                      loading={goalResultMutation.isPending}
                      onClick={() => goalResultMutation.mutate(goalDetail.id)}
                    >
                      Enregistrer le résultat
                    </Button>
                  </Stack>
                </Paper>
              )
            )}
            <Group justify="flex-end">
              <Button
                color="red"
                variant="light"
                leftSection={<Trash2 size={15} />}
                onClick={() =>
                  confirmAction({
                    title: "Supprimer l'objectif",
                    message: `« ${goalDetail.title} » sera retiré du calendrier.`,
                    confirmLabel: "Supprimer l'objectif",
                    onConfirm: () => deleteGoalMutation.mutate(goalDetail.id),
                  })
                }
              >
                Supprimer
              </Button>
            </Group>
          </Stack>
        )}
      </Modal>
    </Stack>
  );
}
