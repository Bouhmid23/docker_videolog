import { useEffect, useMemo, useState } from "react";
import {
  ActionIcon,
  Button,
  Group,
  Modal,
  NumberInput,
  Paper,
  Select,
  Stack,
  Text,
  TextInput,
  Textarea,
  Tooltip,
} from "@mantine/core";
import { MessageSquarePlus, Plus, Repeat, Trash2 } from "lucide-react";
import { SPORTS, getSportMeta } from "../../lib/constants";
import { effortLevel } from "../../lib/effort";
import type {
  WorkoutBlockPreview,
  WorkoutStep,
  WorkoutStepKind,
} from "../../types";
import { WorkoutIntensityBar } from "./WorkoutIntensityBar";

const INTENSITY_PRESETS = [
  { value: "facile", label: "Facile", min: 55, max: 65 },
  { value: "moderee", label: "Modérée", min: 70, max: 80 },
  { value: "soutenue", label: "Soutenue", min: 85, max: 95 },
  { value: "intense", label: "Intense", min: 98, max: 110 },
] as const;

/** Intensité en %, calculée comme le serveur : la cible peut être en %, en ressenti sur 10, ou absente. */
function stepPct(step: WorkoutStep): number {
  const vals = [step.target_min, step.target_max].filter((v): v is number => v != null);
  const mid = vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : null;
  if (mid != null && ["ftp_pct", "lthr_pct", "pace_pct"].includes(step.target_type)) return mid;
  if (mid != null && step.target_type === "rpe") return (0.35 + mid * 0.08) * 100;
  // « open » : les niveaux choisis ici gardent leur pourcentage
  if (mid != null && step.target_type === "open" && mid > 10) return mid;
  return { warmup: 60, recovery: 55, rest: 45, cooldown: 55, active: 85, repeat: 70 }[step.kind] ?? 70;
}

function intensityValueFromStep(step: WorkoutStep): string {
  const avg = stepPct(step);
  if (avg < 68) return "facile";
  if (avg < 83) return "moderee";
  if (avg < 97) return "soutenue";
  return "intense";
}

const mk = (kind: WorkoutStepKind, minutes: number, min: number, max: number): WorkoutStep => ({
  kind,
  duration_s: Math.round(minutes * 60),
  target_type: "ftp_pct",
  target_min: min,
  target_max: max,
});
const repeatBlock = (count: number, steps: WorkoutStep[]): WorkoutStep => ({
  kind: "repeat",
  target_type: "open",
  repeat_count: count,
  steps,
});

const EXAMPLES: { label: string; steps: WorkoutStep[] }[] = [
  { label: "Tranquille", steps: [mk("warmup", 10, 55, 65), mk("active", 30, 65, 75), mk("cooldown", 5, 50, 55)] },
  {
    label: "Fractionné",
    steps: [mk("warmup", 15, 55, 65), repeatBlock(6, [mk("active", 3, 98, 110), mk("recovery", 2, 55, 65)]), mk("cooldown", 10, 50, 55)],
  },
  {
    label: "Renforcement",
    steps: [mk("warmup", 5, 55, 65), repeatBlock(4, [mk("active", 0.75, 85, 95), mk("rest", 0.5, 45, 55)]), mk("cooldown", 5, 50, 55)],
  },
];

const KINDS = [
  { value: "warmup", label: "Échauffement" },
  { value: "active", label: "Effort" },
  { value: "recovery", label: "Récupération" },
  { value: "cooldown", label: "Retour calme" },
  { value: "rest", label: "Repos" },
];

/** Une étape : type, durée, intensité ; la consigne n'apparaît que si on la demande. */
function StepRow({
  step: s,
  showReps,
  shortSteps,
  onChange,
  onRemove,
}: {
  step: WorkoutStep;
  showReps: boolean;
  shortSteps: boolean;
  onChange: (patch: Partial<WorkoutStep>) => void;
  onRemove: () => void;
}) {
  const [noteOpen, setNoteOpen] = useState(false);
  return (
    <Group gap="xs" align="flex-end" wrap="wrap">
      <Select
        label="Type"
        size="xs"
        style={{ width: 130 }}
        allowDeselect={false}
        value={s.kind}
        onChange={(v) => v && onChange({ kind: v as WorkoutStepKind })}
        data={KINDS}
      />
      <NumberInput
        label="Durée (min)"
        size="xs"
        style={{ width: 90 }}
        min={0}
        max={600}
        step={shortSteps ? 0.25 : 1}
        decimalScale={2}
        decimalSeparator=","
        allowedDecimalSeparators={[",", "."]}
        placeholder={s.distance_m ? `${s.distance_m} m` : undefined}
        value={s.duration_s == null ? "" : Math.round((s.duration_s / 60) * 100) / 100}
        onChange={(v) => {
          if (typeof v === "number") onChange({ duration_s: Math.round(v * 60) });
        }}
      />
      {showReps && (
        <NumberInput
          label="Mouvements"
          size="xs"
          style={{ width: 95 }}
          min={1}
          max={500}
          placeholder="—"
          value={s.reps ?? ""}
          onChange={(v) => onChange({ reps: v === "" || v == null ? null : Math.max(1, Number(v)) })}
        />
      )}
      <Select
        label="Intensité"
        size="xs"
        style={{ width: 120 }}
        allowDeselect={false}
        value={intensityValueFromStep(s)}
        onChange={(v) => {
          const preset = INTENSITY_PRESETS.find((p) => p.value === v);
          if (preset) onChange({ target_type: "open", target_min: preset.min, target_max: preset.max });
        }}
        data={INTENSITY_PRESETS.map((p) => ({ value: p.value, label: p.label }))}
      />
      {(noteOpen || s.note) && (
        <TextInput
          label="Consigne"
          size="xs"
          style={{ flex: 1, minWidth: 140 }}
          placeholder="Ex : cadence souple"
          autoFocus={noteOpen}
          value={s.note ?? ""}
          onChange={(e) => {
            setNoteOpen(true);
            onChange({ note: e.currentTarget.value || null });
          }}
        />
      )}
      <Group gap={4} ml="auto" wrap="nowrap">
        {!noteOpen && !s.note && (
          <Tooltip withArrow label="Ajouter une consigne">
            <ActionIcon variant="subtle" color="gray" aria-label="Ajouter une consigne" onClick={() => setNoteOpen(true)}>
              <MessageSquarePlus size={14} />
            </ActionIcon>
          </Tooltip>
        )}
        <Tooltip withArrow label="Retirer cette étape">
          <ActionIcon color="red" variant="subtle" aria-label="Retirer cette étape" onClick={onRemove}>
            <Trash2 size={14} />
          </ActionIcon>
        </Tooltip>
      </Group>
    </Group>
  );
}

export interface WorkoutBuilderModalProps {
  opened: boolean;
  onClose: () => void;
  titleLabel: string;
  initialName?: string;
  initialSport?: string;
  initialDescription?: string;
  initialSteps?: WorkoutStep[];
  saving?: boolean;
  onSave: (payload: {
    name: string;
    sport: string;
    description: string;
    steps: WorkoutStep[];
  }) => void;
}

function estimateLocal(steps: WorkoutStep[]): {
  durS: number;
  tss: number;
  blocks: WorkoutBlockPreview[];
} {
  let durS = 0;
  let tss = 0;
  const blocks: WorkoutBlockPreview[] = [];

  const pushFlat = (list: WorkoutStep[]) => {
    for (const s of list) {
      if (s.kind === "repeat") {
        const count = Math.max(1, s.repeat_count || 1);
        for (let i = 0; i < count; i++) pushFlat(s.steps || []);
        continue;
      }
      const ifVal = stepPct(s) / 100;
      const d =
        s.duration_s ??
        (s.distance_m
          ? Math.round((s.distance_m / 1000) * (300 / Math.max(0.4, ifVal)))
          : s.reps
            ? Math.max(15, s.reps * 4)
            : 300);
      durS += d;
      tss += (d / 3600) * (ifVal * ifVal) * 100;
      blocks.push({
        index: blocks.length,
        kind: s.kind,
        duration_s: d,
        reps: s.reps ?? null,
        intensity_pct: Math.round(ifVal * 100),
      });
    }
  };
  pushFlat(steps);
  return { durS, tss: Math.round(tss * 10) / 10, blocks };
}

export function WorkoutBuilderModal({
  opened,
  onClose,
  titleLabel,
  initialName = "",
  initialSport = "cyclisme",
  initialDescription = "",
  initialSteps,
  saving = false,
  onSave,
}: WorkoutBuilderModalProps) {
  const [name, setName] = useState(initialName);
  const [sport, setSport] = useState(initialSport);
  const [description, setDescription] = useState(initialDescription);
  const [steps, setSteps] = useState<WorkoutStep[]>(initialSteps?.length ? initialSteps : EXAMPLES[0].steps);

  useEffect(() => {
    if (!opened) return;
    setName(initialName);
    setSport(initialSport);
    setDescription(initialDescription);
    setSteps(initialSteps?.length ? initialSteps : EXAMPLES[0].steps);
  }, [opened, initialName, initialSport, initialDescription, initialSteps]);

  const preview = useMemo(() => estimateLocal(steps), [steps]);
  const sportMeta = getSportMeta(sport);
  const useShortSteps =
    sportMeta.category === "strength" ||
    sport === "boxe_combat" ||
    sport === "escalade";

  const updateStep = (idx: number, patch: Partial<WorkoutStep>) => {
    setSteps((prev) => prev.map((s, i) => (i === idx ? { ...s, ...patch } : s)));
  };

  const updateChild = (idx: number, child: number, patch: Partial<WorkoutStep>) => {
    updateStep(idx, { steps: (steps[idx].steps ?? []).map((c, i) => (i === child ? { ...c, ...patch } : c)) });
  };
  const removeChild = (idx: number, child: number) => {
    const rest = (steps[idx].steps ?? []).filter((_, i) => i !== child);
    if (rest.length) updateStep(idx, { steps: rest });
    else removeStep(idx);
  };
  const addRepeat = () => {
    setSteps((prev) => [
      ...prev,
      repeatBlock(4, [mk("active", useShortSteps ? 0.75 : 3, 98, 110), mk("recovery", useShortSteps ? 0.5 : 2, 55, 65)]),
    ]);
  };
  // au moins 5 secondes par étape
  const clean = (list: WorkoutStep[]): WorkoutStep[] =>
    list.map((s) =>
      s.kind === "repeat"
        ? { ...s, steps: clean(s.steps ?? []) }
        : s.duration_s != null && s.duration_s < 5
          ? { ...s, duration_s: 5 }
          : s
    );
  const effort = effortLevel(preview.tss, preview.durS);

  const addStep = () => {
    setSteps((prev) => [
      ...prev,
      {
        kind: "active",
        duration_s: useShortSteps ? 45 : 300,
        reps: sportMeta.supportsReps ? 12 : null,
        target_type: sportMeta.supportsPower ? "ftp_pct" : "open",
        target_min: 85,
        target_max: 95,
      },
    ]);
  };

  const removeStep = (idx: number) => {
    setSteps((prev) => prev.filter((_, i) => i !== idx));
  };

  return (
    <Modal opened={opened} onClose={onClose} title={titleLabel} size="lg">
      <Stack gap="sm">
        <Group grow>
          <TextInput
            label="Nom de la séance"
            placeholder="Ex : Seuil 3x10 min / Circuit HIIT"
            value={name}
            onChange={(e) => setName(e.currentTarget.value)}
            required
          />
          <Select
            label="Sport"
            searchable
            value={sport}
            onChange={(v) => v && setSport(v)}
            data={SPORTS}
          />
        </Group>

        <Textarea
          label="Consignes"
          value={description}
          onChange={(e) => setDescription(e.currentTarget.value)}
          rows={2}
        />

        {!initialSteps && (
          <Group gap="xs">
            <Text size="xs" c="dimmed">
              Partir d&apos;un exemple :
            </Text>
            {EXAMPLES.map((ex) => (
              <Button key={ex.label} size="compact-xs" variant="light" onClick={() => setSteps(ex.steps)}>
                {ex.label}
              </Button>
            ))}
          </Group>
        )}

        <Paper withBorder p="xs" radius="md">
          <Group justify="space-between" mb={6}>
            <Text size="sm" fw={700}>
              {Math.round(preview.durS / 60)} min
            </Text>
            {effort && (
              <Tooltip withArrow label="Difficulté moyenne de la séance">
                <Text size="sm" fw={700} c={effort.color} style={{ cursor: "help" }}>
                  {effort.label}
                </Text>
              </Tooltip>
            )}
          </Group>
          <WorkoutIntensityBar blocks={preview.blocks} height={44} />
        </Paper>

        <Stack gap="xs">
          <Text size="sm" fw={600}>
            Déroulé
          </Text>

          {steps.map((s, idx) =>
            s.kind === "repeat" ? (
              <Paper key={idx} withBorder p="xs" radius="sm" style={{ borderColor: "#18abf8" }}>
                <Stack gap="xs">
                  <Group justify="space-between">
                    <Group gap="xs">
                      <Text size="sm" fw={600}>
                        Répéter
                      </Text>
                      <NumberInput
                        aria-label="Nombre de répétitions"
                        size="xs"
                        w={70}
                        min={1}
                        max={100}
                        value={s.repeat_count ?? 1}
                        onChange={(v) => typeof v === "number" && v >= 1 && updateStep(idx, { repeat_count: v })}
                      />
                      <Text size="sm" fw={600}>
                        fois
                      </Text>
                    </Group>
                    <Tooltip withArrow label="Retirer ce bloc">
                      <ActionIcon color="red" variant="subtle" aria-label="Retirer ce bloc" onClick={() => removeStep(idx)}>
                        <Trash2 size={14} />
                      </ActionIcon>
                    </Tooltip>
                  </Group>
                  {(s.steps ?? []).map((child, i) => (
                    <StepRow
                      key={i}
                      step={child}
                      showReps={sportMeta.supportsReps}
                      shortSteps={useShortSteps}
                      onChange={(patch) => updateChild(idx, i, patch)}
                      onRemove={() => removeChild(idx, i)}
                    />
                  ))}
                </Stack>
              </Paper>
            ) : (
              <Paper key={idx} withBorder p="xs" radius="sm">
                <StepRow
                  step={s}
                  showReps={sportMeta.supportsReps}
                  shortSteps={useShortSteps}
                  onChange={(patch) => updateStep(idx, patch)}
                  onRemove={() => removeStep(idx)}
                />
              </Paper>
            )
          )}

          <Group gap="xs">
            <Button size="xs" variant="light" leftSection={<Plus size={14} />} onClick={addStep}>
              Ajouter une étape
            </Button>
            <Tooltip withArrow multiline w={220} label="Un effort et une récupération, répétés plusieurs fois">
              <Button size="xs" variant="light" leftSection={<Repeat size={14} />} onClick={addRepeat}>
                Ajouter une répétition
              </Button>
            </Tooltip>
          </Group>
        </Stack>

        <Group justify="flex-end" mt="md">
          <Button variant="default" onClick={onClose}>
            Annuler
          </Button>
          <Button
            loading={saving}
            disabled={!name.trim() || steps.length === 0}
            onClick={() => onSave({ name: name.trim(), sport, description, steps: clean(steps) })}
          >
            Enregistrer
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
