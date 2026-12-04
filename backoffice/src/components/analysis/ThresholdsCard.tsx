import { Calculator, Check, Info } from "lucide-react";
import { useMemo, useState, type ChangeEvent } from "react";
import {
  Badge,
  Button,
  Card,
  Group,
  Select,
  Stack,
  Text,
  TextInput,
  ThemeIcon,
  Title,
  Tooltip,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiFetch } from "../../lib/api";
import { SPORTS, formatSportLabel, getSportMeta } from "../../lib/constants";
import { sportVisual } from "../../lib/sportVisual";
import type { ThresholdProfile } from "../../types";

export interface ThresholdsCardProps {
  orgId: string;
  uid: string;
  canEdit?: boolean;
  /** Affiche le titre de la carte (à masquer quand la carte est déjà sous un titre). */
  showTitle?: boolean;
}

/** Sports mis en avant ; les autres passent par la liste « Autre sport ». */
const MAIN_SPORTS = ["cyclisme", "course à pied", "natation", "aviron"];

/** Niveaux d'effort en mots simples (le chiffre de la zone donne le rang). */
const LEVELS = [
  { label: "Très facile", color: "#4dabf7" },
  { label: "Facile", color: "#3ddc97" },
  { label: "Soutenu", color: "#94d82d" },
  { label: "Dur", color: "#fcc419" },
  { label: "Très dur", color: "#ff922b" },
  { label: "Maximal", color: "#fa5252" },
  { label: "Sprint", color: "#be4bdb" },
];

function mmss(sec: number | null | undefined): string {
  if (!sec) return "";
  const m = Math.floor(sec / 60);
  const s = Math.round(sec % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

/** « 4:05 » → 245 ; renvoie null si vide, NaN si illisible. */
function parseMmss(v: string): number | null {
  const t = v.trim();
  if (!t) return null;
  const m = /^(\d{1,2})[:'.](\d{1,2})$/.exec(t);
  if (!m) return Number.NaN;
  return Number(m[1]) * 60 + Number(m[2]);
}

function toNum(v: string): number | null {
  const t = v.trim();
  if (!t) return null;
  const n = Number(t.replace(",", "."));
  return Number.isFinite(n) ? n : Number.NaN;
}

interface Step {
  name: string;
  range: string;
  color: string;
  official: string;
}

function levelsFor(p: ThresholdProfile | undefined): { unit: string; steps: Step[] } | null {
  if (!p) return null;
  const rank = (z: string) => Math.max(0, Math.min(LEVELS.length - 1, (Number(/\d+/.exec(z)?.[0]) || 1) - 1));
  if (p.power_zones.length > 0) {
    return {
      unit: "Puissance, en watts",
      steps: p.power_zones.map((z) => {
        const lv = LEVELS[rank(z.zone)];
        return {
          name: lv.label,
          color: lv.color,
          official: z.name,
          range: z.max_w != null ? `${z.min_w} à ${z.max_w} W` : `à partir de ${z.min_w} W`,
        };
      }),
    };
  }
  if (p.hr_zones.length > 0) {
    return {
      unit: "Battements du cœur par minute",
      steps: p.hr_zones.map((z) => {
        const lv = LEVELS[rank(z.zone)];
        return {
          name: lv.label,
          color: lv.color,
          official: z.name,
          range: z.max_bpm != null ? `${z.min_bpm} à ${z.max_bpm}` : `à partir de ${z.min_bpm}`,
        };
      }),
    };
  }
  if (p.pace_zones.length > 0) {
    return {
      unit: "Allure, en minutes par km",
      steps: p.pace_zones.map((z) => {
        const lv = LEVELS[rank(z.zone)];
        const slow = z.slow_s_per_km != null ? mmss(z.slow_s_per_km) : null;
        const fast = z.fast_s_per_km != null ? mmss(z.fast_s_per_km) : null;
        return {
          name: lv.label,
          color: lv.color,
          official: z.name,
          range: slow && fast ? `${fast} à ${slow}` : slow ? `plus lent que ${slow}` : fast ? `plus vite que ${fast}` : "—",
        };
      }),
    };
  }
  return null;
}

export function ThresholdsCard({ orgId, uid, canEdit = true, showTitle = true }: ThresholdsCardProps) {
  const queryClient = useQueryClient();
  const [sport, setSport] = useState("cyclisme");
  const [effectiveFrom, setEffectiveFrom] = useState(() => new Date().toISOString().slice(0, 10));
  // Ce que l'utilisateur a modifié ; tant qu'un champ n'est pas touché, on montre la valeur actuelle.
  const [edits, setEdits] = useState<Record<string, string>>({});

  const { data } = useQuery<{ items: ThresholdProfile[] }>({
    queryKey: ["thresholds", orgId, uid],
    queryFn: () => apiFetch<{ items: ThresholdProfile[] }>(`/v1/orgs/${orgId}/athletes/${uid}/thresholds`),
    enabled: Boolean(orgId && uid),
  });

  const items = data?.items ?? [];
  const forSport = items.find((item) => item.sport === sport);
  const sportMeta = getSportMeta(sport);

  const current: Record<string, string> = {
    ftp: forSport?.ftp_w != null ? String(forSport.ftp_w) : "",
    lthr: forSport?.lthr_bpm != null ? String(forSport.lthr_bpm) : "",
    pace: mmss(forSport?.threshold_pace_s_per_km),
    pace500: mmss(forSport?.pace_500m_s),
    css: mmss(forSport?.css_s_per_100m),
    hrMax: forSport?.hr_max != null ? String(forSport.hr_max) : "",
    hrRest: forSport?.hr_rest != null ? String(forSport.hr_rest) : "",
  };
  const val = (k: string) => edits[k] ?? current[k];
  const setVal = (k: string) => (e: ChangeEvent<HTMLInputElement>) => {
    const v = e.currentTarget.value;
    setEdits((prev) => ({ ...prev, [k]: v }));
  };

  const parsed = {
    ftp: toNum(val("ftp")),
    lthr: toNum(val("lthr")),
    pace: parseMmss(val("pace")),
    pace500: parseMmss(val("pace500")),
    css: parseMmss(val("css")),
    hrMax: toNum(val("hrMax")),
    hrRest: toNum(val("hrRest")),
  };
  const invalid = Object.entries(parsed)
    .filter(([, v]) => Number.isNaN(v))
    .map(([k]) => k);

  const saveMutation = useMutation({
    mutationFn: () =>
      apiFetch(`/v1/orgs/${orgId}/athletes/${uid}/thresholds`, {
        method: "PUT",
        body: JSON.stringify({
          sport,
          effective_from: effectiveFrom,
          ftp_w: parsed.ftp,
          lthr_bpm: parsed.lthr,
          threshold_pace_s_per_km: parsed.pace,
          pace_500m_s: parsed.pace500,
          css_s_per_100m: parsed.css,
          hr_max: parsed.hrMax,
          hr_rest: parsed.hrRest,
          zones_model: "coggan_7",
          recalculate_activities: true,
        }),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["thresholds", orgId, uid] });
      setEdits({});
      setCalculated(null);
      notifications.show({ color: "teal", message: "Réglages enregistrés : les chiffres d'effort sont recalculés." });
    },
    onError: (err) => {
      notifications.show({
        color: "red",
        message: err instanceof ApiError ? err.detail : "Erreur lors de l'enregistrement.",
      });
    },
  });

  const [estimating, setEstimating] = useState(false);
  const [calculated, setCalculated] = useState<string[] | null>(null);
  /** Propose des repères d'après les meilleures performances des 4 derniers mois (rien n'est enregistré). */
  const estimate = async () => {
    setEstimating(true);
    try {
      const from = new Date(Date.now() - 120 * 86_400_000).toISOString().slice(0, 10);
      const res = await apiFetch<{ power: Record<string, number>; hr: Record<string, number> }>(
        `/v1/orgs/${orgId}/analytics/mean-max?uid=${uid}&sport=${encodeURIComponent(sport)}&from=${from}`
      );
      const found: string[] = [];
      const next: Record<string, string> = {};
      if (sportMeta.supportsPower) {
        const p60 = res.power["3600"];
        const p20 = res.power["1200"];
        const ftp = p60 ? Math.round(p60) : p20 ? Math.round(p20 * 0.95) : null;
        if (ftp) {
          next.ftp = String(ftp);
          found.push(`puissance ${ftp} W`);
        }
      }
      const h60 = res.hr["3600"];
      const h20 = res.hr["1200"];
      const lthr = h60 ? Math.round(h60) : h20 ? Math.round(h20 * 0.95) : null;
      if (lthr) {
        next.lthr = String(lthr);
        found.push(`cœur soutenu ${lthr} bpm`);
      }
      const hrValues = Object.values(res.hr);
      if (hrValues.length > 0) {
        const mx = Math.round(Math.max(...hrValues));
        next.hrMax = String(mx);
        found.push(`cœur max ${mx} bpm`);
      }
      if (found.length === 0) {
        notifications.show({
          color: "yellow",
          message: "Pas assez de séances avec puissance ou cœur pour estimer. Saisis les repères à la main.",
        });
      } else {
        setEdits((prev) => ({ ...prev, ...next }));
        setCalculated(found);
      }
    } catch (e) {
      notifications.show({
        color: "red",
        message: e instanceof ApiError ? e.detail : "Estimation impossible pour le moment.",
      });
    } finally {
      setEstimating(false);
    }
  };

  const levels = useMemo(() => levelsFor(forSport), [forSport]);
  const sinceLabel = (iso: string) =>
    new Date(`${iso}T00:00:00`).toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" });
  const mainSet = new Set(MAIN_SPORTS);
  const pick = (s: string) => {
    setSport(s);
    setEdits({});
    setCalculated(null);
  };

  const statusBadge = forSport ? (
    <Badge variant="light" color="teal">
      Renseigné depuis le {sinceLabel(forSport.effective_from)}
    </Badge>
  ) : (
    <Badge variant="light" color="yellow">
      Pas encore renseigné pour {formatSportLabel(sport).toLowerCase()}
    </Badge>
  );

  const Lbl = ({ text, help }: { text: string; help: string }) => (
    <Group gap={4} wrap="nowrap" component="span" style={{ display: "inline-flex" }}>
      <span style={{ whiteSpace: "nowrap" }}>{text}</span>
      <Tooltip label={help} multiline w={220} withArrow events={{ hover: true, focus: true, touch: true }}>
        <span style={{ display: "inline-flex", cursor: "help" }} tabIndex={0} aria-label={help}>
          <Info size={13} aria-hidden />
        </span>
      </Tooltip>
    </Group>
  );
  const timeErr = (k: string) => (invalid.includes(k) ? "Écris par exemple 4:05" : undefined);
  const numErr = (k: string, ex: string) => (invalid.includes(k) ? `Un nombre, par exemple ${ex}` : undefined);

  return (
    <Card withBorder radius="md" p="md">
      <Stack gap="md">
        {showTitle && <Title order={4}>Réglages de l&apos;athlète</Title>}

        {canEdit && (
          <Stack gap="md">
            <div>
              <Group justify="space-between" align="center" mb={6} wrap="wrap" gap="xs">
                <Text size="sm" fw={600}>
                  1. Pour quel sport ?
                </Text>
                {statusBadge}
              </Group>
              <Group gap="xs">
                {MAIN_SPORTS.map((s) => {
                  const v = sportVisual(s);
                  return (
                    <Button
                      key={s}
                      size="compact-md"
                      variant={sport === s ? "filled" : "default"}
                      leftSection={<v.icon size={16} aria-hidden />}
                      onClick={() => pick(s)}
                    >
                      {formatSportLabel(s).replace(/ \(.*\)/, "")}
                    </Button>
                  );
                })}
                <Select
                  size="xs"
                  w={190}
                  placeholder="Autre sport…"
                  searchable
                  aria-label="Autre sport"
                  value={mainSet.has(sport) ? null : sport}
                  onChange={(v) => v && pick(v)}
                  data={SPORTS.filter((s) => !mainSet.has(s.value))}
                />
              </Group>
            </div>

            <div>
              <Text size="sm" fw={600} mb={8}>
                2. Ses repères
              </Text>
              {calculated ? (
                <Group
                  gap="sm"
                  wrap="nowrap"
                  align="center"
                  p="sm"
                  mb="sm"
                  style={{ border: "1px solid rgba(61,220,151,0.45)", background: "rgba(61,220,151,0.08)", borderRadius: 10 }}
                >
                  <ThemeIcon variant="light" color="teal" size={34} radius="md" style={{ flexShrink: 0 }}>
                    <Check size={18} aria-hidden />
                  </ThemeIcon>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <Text size="sm" fw={700}>
                      Repères calculés d&apos;après ses séances : {calculated.join(" · ")}
                    </Text>
                    <Text size="xs" c="dimmed">
                      Ce sont des estimations. Le cœur au repos se mesure le matin au réveil : il reste à saisir à la main. Vérifie
                      les cases, puis clique sur Enregistrer.
                    </Text>
                  </div>
                  <Button
                    size="compact-sm"
                    variant="subtle"
                    color="gray"
                    onClick={() => {
                      setEdits({});
                      setCalculated(null);
                    }}
                  >
                    Annuler le calcul
                  </Button>
                </Group>
              ) : (
                <Group
                  gap="sm"
                  wrap="wrap"
                  align="center"
                  justify="space-between"
                  p="sm"
                  mb="sm"
                  style={{ border: "1px dashed rgba(24,171,248,0.5)", background: "rgba(24,171,248,0.06)", borderRadius: 10 }}
                >
                  <Group gap="sm" wrap="nowrap" align="center" style={{ flex: 1, minWidth: 240 }}>
                    <ThemeIcon variant="light" size={34} radius="md" style={{ flexShrink: 0 }}>
                      <Calculator size={18} aria-hidden />
                    </ThemeIcon>
                    <div>
                      <Text size="sm" fw={700}>
                        Tu ne connais pas ses repères ?
                      </Text>
                      <Text size="xs" c="dimmed">
                        On peut les calculer pour toi à partir de ses meilleures séances des 4 derniers mois (puissance
                        et cœur). Rien n&apos;est enregistré avant ton clic sur Enregistrer.
                      </Text>
                    </div>
                  </Group>
                  <Button leftSection={<Calculator size={16} aria-hidden />} loading={estimating} onClick={estimate}>
                    Calculer ses repères
                  </Button>
                </Group>
              )}
              <div style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "flex-start" }} className="vl-thr-row">
                {sportMeta.supportsPower && (
                  <TextInput
                    inputWrapperOrder={["label", "input", "description", "error"]}
                    label={<Lbl text="Puissance sur 1 heure" help={"En watts : sa meilleure moyenne sur 1 h d'effort à fond."} />}
                    placeholder="ex : 260"
                    rightSection={<Text size="xs" c="dimmed">W</Text>}
                    rightSectionWidth={34}
                    inputMode="numeric"
                    value={val("ftp")}
                    onChange={setVal("ftp")}
                    error={numErr("ftp", "260")}
                  />
                )}
                {sportMeta.supportsPaceKm && (
                  <TextInput
                    inputWrapperOrder={["label", "input", "description", "error"]}
                    label={<Lbl text="Allure sur 1 heure" help={"En minutes et secondes par kilomètre."} />}
                    placeholder="ex : 4:05"
                    rightSection={<Text size="xs" c="dimmed">/km</Text>}
                    rightSectionWidth={40}
                    value={val("pace")}
                    onChange={setVal("pace")}
                    error={timeErr("pace")}
                  />
                )}
                {sportMeta.supportsPace500m && (
                  <TextInput
                    inputWrapperOrder={["label", "input", "description", "error"]}
                    label={<Lbl text="Allure sur 1 heure" help={"En minutes et secondes pour 500 mètres."} />}
                    placeholder="ex : 1:50"
                    rightSection={<Text size="xs" c="dimmed">/500 m</Text>}
                    rightSectionWidth={58}
                    value={val("pace500")}
                    onChange={setVal("pace500")}
                    error={timeErr("pace500")}
                  />
                )}
                {sportMeta.supportsCss && (
                  <TextInput
                    inputWrapperOrder={["label", "input", "description", "error"]}
                    label={<Lbl text="Vitesse de nage" help={"Temps pour 100 m à un rythme soutenu."} />}
                    placeholder="ex : 1:35"
                    rightSection={<Text size="xs" c="dimmed">/100 m</Text>}
                    rightSectionWidth={60}
                    value={val("css")}
                    onChange={setVal("css")}
                    error={timeErr("css")}
                  />
                )}
                <TextInput
                  inputWrapperOrder={["label", "input", "description", "error"]}
                  label={<Lbl text="Cœur en effort" help={"Battements par minute quand l'effort est dur mais tenable."} />}
                  placeholder="ex : 170"
                  rightSection={<Text size="xs" c="dimmed">bpm</Text>}
                  rightSectionWidth={42}
                  inputMode="numeric"
                  value={val("lthr")}
                  onChange={setVal("lthr")}
                  error={numErr("lthr", "170")}
                />
                <TextInput
                  inputWrapperOrder={["label", "input", "description", "error"]}
                  label={<Lbl text="Cœur au maximum" help={"Le plus haut nombre de battements qu'il a atteint."} />}
                  placeholder="ex : 190"
                  rightSection={<Text size="xs" c="dimmed">bpm</Text>}
                  rightSectionWidth={42}
                  inputMode="numeric"
                  value={val("hrMax")}
                  onChange={setVal("hrMax")}
                  error={numErr("hrMax", "190")}
                />
                <TextInput
                  inputWrapperOrder={["label", "input", "description", "error"]}
                  label={<Lbl text="Cœur au repos" help={"Battements par minute le matin, allongé."} />}
                  placeholder="ex : 52"
                  rightSection={<Text size="xs" c="dimmed">bpm</Text>}
                  rightSectionWidth={42}
                  inputMode="numeric"
                  value={val("hrRest")}
                  onChange={setVal("hrRest")}
                  error={numErr("hrRest", "52")}
                />
                <TextInput
                  inputWrapperOrder={["label", "input", "description", "error"]}
                  label={<Lbl text="Depuis le" help="Date à partir de laquelle ces réglages comptent." />}
                  type="date"
                  style={{ flex: "0 1 150px", minWidth: 140 }}
                  value={effectiveFrom}
                  onChange={(e) => setEffectiveFrom(e.currentTarget.value)}
                />
                <div style={{ flex: "0 0 auto", width: 130 }}>
                  <div style={{ height: 22 }} aria-hidden />
                  <Tooltip label="Ses chiffres d'effort sont ensuite recalculés." withArrow>
                  <Button
                    fullWidth
                    onClick={() => saveMutation.mutate()}
                    loading={saveMutation.isPending}
                    disabled={invalid.length > 0}
                  >
                    Enregistrer
                  </Button>
                  </Tooltip>
                </div>
              </div>
            </div>
          </Stack>
        )}

        {levels && (
          <div>
            <Text size="sm" fw={600}>
              Ses niveaux d&apos;effort
            </Text>
            <Text size="xs" c="dimmed" mb={8}>
              {levels.unit}. Plus on va vers la droite, plus c&apos;est dur.
            </Text>
            <div
              style={{
                display: "grid",
                gridTemplateColumns: `repeat(${levels.steps.length}, minmax(86px, 1fr))`,
                gap: 6,
                overflowX: "auto",
              }}
            >
              {levels.steps.map((st, i) => (
                <Tooltip key={i} label={st.official} withArrow>
                  <div
                    style={{
                      borderRadius: 10,
                      padding: "8px 8px 10px",
                      background: `${st.color}14`,
                      borderTop: `4px solid ${st.color}`,
                    }}
                  >
                    <Text size="xs" fw={800} c={st.color} lh={1.2}>
                      {st.name}
                    </Text>
                    <Text size="xs" fw={600} mt={4} lh={1.3}>
                      {st.range}
                    </Text>
                  </div>
                </Tooltip>
              ))}
            </div>
          </div>
        )}
        {!levels && forSport && (
          <Text size="sm" c="dimmed">
            Les niveaux d&apos;effort apparaîtront dès qu&apos;un repère (puissance, allure ou cœur) est renseigné.
          </Text>
        )}
      </Stack>
    </Card>
  );
}
