import { useState } from "react";
import {
  Button,
  Card,
  Group,
  Modal,
  Select,
  SimpleGrid,
  Stack,
  Text,
  TextInput,
  ThemeIcon,
  Title,
  Tooltip,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarPlus, Copy, Dumbbell, Pencil, Plus, Trash2 } from "lucide-react";
import { useAuth } from "../../auth/AuthProvider";
import { PlanTemplateForm } from "../../components/planning/PlanTemplateForm";
import { WorkoutBuilderModal } from "../../components/planning/WorkoutBuilderModal";
import { WorkoutIntensityBar } from "../../components/planning/WorkoutIntensityBar";
import { ApiError, apiFetch } from "../../lib/api";
import { SPORTS, formatSportLabel } from "../../lib/constants";
import { sessionEffort } from "../../lib/effort";
import { sportVisual } from "../../lib/sportVisual";
import { summarizeBlocks } from "../../lib/workoutText";
import type { WorkoutStep, WorkoutTemplate } from "../../types";
import { confirmAction } from "../../components/ui/confirm";
import { ListSkeleton } from "../../components/ui/Skeletons";

export function WorkoutsLibraryPage() {
  const { activeMembership } = useAuth();
  const orgId = activeMembership?.org_id ?? "";
  const role = activeMembership?.role ?? "athlete";
  const isStaff = role === "owner" || role === "admin" || role === "coach";
  const queryClient = useQueryClient();

  const [sportFilter, setSportFilter] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [modalOpened, { open: openModal, close: closeModal }] =
    useDisclosure(false);
  const [editingTemplate, setEditingTemplate] = useState<WorkoutTemplate | null>(
    null
  );

  const [detail, setDetail] = useState<WorkoutTemplate | null>(null);
  const [planning, setPlanning] = useState(false);
  const detailEffort = detail ? sessionEffort(detail.blocks) : null;

  const { data, isLoading } = useQuery<{ items: WorkoutTemplate[] }>({
    queryKey: ["workout-templates", orgId, sportFilter],
    queryFn: () => {
      const q = sportFilter ? `?sport=${encodeURIComponent(sportFilter)}` : "";
      return apiFetch<{ items: WorkoutTemplate[] }>(
        `/v1/orgs/${orgId}/workouts/templates${q}`
      );
    },
    enabled: Boolean(orgId),
  });

  const createMutation = useMutation({
    mutationFn: (payload: {
      name: string;
      sport: string;
      description: string;
      steps: WorkoutStep[];
    }) =>
      apiFetch(`/v1/orgs/${orgId}/workouts/templates`, {
        method: "POST",
        body: JSON.stringify(payload),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["workout-templates", orgId] });
      closeModal();
      notifications.show({ color: "teal", message: "Séance type créée." });
    },
    onError: (err) => {
      notifications.show({
        color: "red",
        message: err instanceof ApiError ? err.detail : "Erreur création.",
      });
    },
  });

  const updateMutation = useMutation({
    mutationFn: ({
      id,
      payload,
    }: {
      id: string;
      payload: {
        name: string;
        sport: string;
        description: string;
        steps: WorkoutStep[];
      };
    }) =>
      apiFetch(`/v1/orgs/${orgId}/workouts/templates/${id}`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["workout-templates", orgId] });
      setEditingTemplate(null);
      closeModal();
      notifications.show({ color: "teal", message: "Séance type mise à jour." });
    },
    onError: (err) => {
      notifications.show({
        color: "red",
        message: err instanceof ApiError ? err.detail : "Erreur modification.",
      });
    },
  });

  const duplicateMutation = useMutation({
    mutationFn: (id: string) =>
      apiFetch(`/v1/orgs/${orgId}/workouts/templates/${id}/duplicate`, {
        method: "POST",
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["workout-templates", orgId] });
      notifications.show({ color: "teal", message: "Séance type dupliquée." });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) =>
      apiFetch(`/v1/orgs/${orgId}/workouts/templates/${id}`, {
        method: "DELETE",
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["workout-templates", orgId] });
      notifications.show({ color: "teal", message: "Séance type supprimée." });
    },
  });

  const items = (data?.items ?? []).filter((t) =>
    t.name.toLowerCase().includes(search.toLowerCase())
  );

  return (
    <Stack gap="md">
      <Group justify="space-between" align="center" wrap="wrap">
        <Group gap="xs">
          <Dumbbell size={24} color="#18abf8" />
          <Title order={2}>Séances types</Title>
        </Group>
        {isStaff && (
          <Button
            leftSection={<Plus size={16} />}
            onClick={() => {
              setEditingTemplate(null);
              openModal();
            }}
          >
            Nouvelle séance type
          </Button>
        )}
      </Group>

      <Group gap="sm" wrap="wrap">
        <TextInput
          placeholder="Rechercher une séance..."
          value={search}
          onChange={(e) => setSearch(e.currentTarget.value)}
          style={{ width: 240 }}
        />
        <Select
          placeholder="Tous les sports"
          clearable
          searchable
          value={sportFilter}
          onChange={setSportFilter}
          data={SPORTS}
          style={{ width: 230 }}
        />
      </Group>

      {isLoading ? (
        <ListSkeleton />
      ) : items.length === 0 ? (
        <Card withBorder p="lg">
          <Text c="dimmed" style={{ textAlign: "center" }}>
            {search || sportFilter
              ? "Aucune séance type ne correspond à votre recherche."
              : "Aucune séance type. Créez-en une avec « Nouvelle séance type » : vous pourrez la réutiliser dans le calendrier."}
          </Text>
        </Card>
      ) : (
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="md">
          {items.map((tpl) => {
            const v = sportVisual(tpl.sport);
            const effort = sessionEffort(tpl.blocks);
            return (
            <Card
              key={tpl.id}
              withBorder
              radius="md"
              p="md"
              className="vl-row vl-row-bordered"
              role="button"
              tabIndex={0}
              aria-label={`Voir la séance ${tpl.name}`}
              onClick={() => {
                setPlanning(false);
                setDetail(tpl);
              }}
              onKeyDown={(e) => {
                if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) {
                  e.preventDefault();
                  setPlanning(false);
                  setDetail(tpl);
                }
              }}
              style={{ borderLeft: `4px solid ${v.color}` }}
            >
              <Stack gap="xs">
                <Group justify="space-between" align="flex-start" wrap="nowrap">
                  <Group gap="sm" wrap="nowrap" style={{ minWidth: 0 }}>
                    <ThemeIcon variant="light" size={38} radius="md" style={{ color: v.color, backgroundColor: `${v.color}26` }}>
                      <v.icon size={20} aria-hidden />
                    </ThemeIcon>
                    <div style={{ minWidth: 0 }}>
                      <Text fw={700} lineClamp={2}>{tpl.name}</Text>
                      <Text size="xs" c="dimmed">{formatSportLabel(tpl.sport)}</Text>
                    </div>
                  </Group>
                </Group>

                {tpl.blocks.length > 0 && (
                  <Tooltip
                    withArrow
                    multiline
                    w={260}
                    events={{ hover: true, focus: true, touch: true }}
                    label={
                      <>
                        {summarizeBlocks(tpl.blocks).map((line, i) => (
                          <div key={i}>• {line}</div>
                        ))}
                      </>
                    }
                  >
                    <div tabIndex={0} aria-label="Déroulé de la séance" style={{ cursor: "help" }}>
                      <WorkoutIntensityBar blocks={tpl.blocks} height={38} />
                    </div>
                  </Tooltip>
                )}

                <Group justify="space-between" gap="xs">
                  <Text size="sm" fw={700}>
                    {Math.round(tpl.estimated_duration_s / 60)} min
                  </Text>
                  {effort && (
                    <Tooltip
                      withArrow
                      multiline
                      w={230}
                      events={{ hover: true, focus: true, touch: true }}
                      label="Difficulté des efforts (hors échauffement et retour au calme) : Facile, Modéré, Dur ou Très dur."
                    >
                      <Text size="sm" fw={700} c={effort.color} tabIndex={0} style={{ cursor: "help" }}>
                        {effort.label}
                      </Text>
                    </Tooltip>
                  )}
                </Group>

                {tpl.description && (
                  <Text size="xs" c="dimmed" lineClamp={2}>
                    {tpl.description}
                  </Text>
                )}
              </Stack>
            </Card>
            );
          })}
        </SimpleGrid>
      )}

      <Modal opened={Boolean(detail)} onClose={() => setDetail(null)} title={detail?.name ?? ""} size="sm">
        {detail && planning && (
          <PlanTemplateForm
            orgId={orgId}
            template={detail}
            onCancel={() => setPlanning(false)}
            onDone={() => setDetail(null)}
          />
        )}
        {detail && !planning && (
          <Stack gap="sm">
            <Text size="sm" c="dimmed">
              {formatSportLabel(detail.sport)} · {Math.round(detail.estimated_duration_s / 60)} min
              {detailEffort && (
                <Text span fw={700} c={detailEffort.color}>
                  {" "}
                  · {detailEffort.label}
                </Text>
              )}
            </Text>
            {detail.blocks.length > 0 && (
              <>
                <WorkoutIntensityBar blocks={detail.blocks} height={38} />
                <Stack gap={2}>
                  {summarizeBlocks(detail.blocks).map((line, i) => (
                    <Text key={i} size="sm">
                      • {line}
                    </Text>
                  ))}
                </Stack>
              </>
            )}
            {detail.description && (
              <Text size="sm" c="dimmed">
                {detail.description}
              </Text>
            )}
            {isStaff && (
              <Button leftSection={<CalendarPlus size={16} />} onClick={() => setPlanning(true)}>
                Planifier
              </Button>
            )}
            {isStaff && (
              <Group justify="space-between" gap="xs">
                <Button
                  size="xs"
                  variant="subtle"
                  color="red"
                  leftSection={<Trash2 size={14} />}
                  onClick={() =>
                    confirmAction({
                      title: "Supprimer la séance type",
                      message: `« ${detail.name} » sera retirée de la bibliothèque. Les séances déjà planifiées restent dans le calendrier.`,
                      confirmLabel: "Supprimer la séance",
                      onConfirm: () => {
                        deleteMutation.mutate(detail.id);
                        setDetail(null);
                      },
                    })
                  }
                >
                  Supprimer
                </Button>
                <Group gap="xs">
                  <Button
                    size="xs"
                    variant="default"
                    leftSection={<Copy size={14} />}
                    loading={duplicateMutation.isPending}
                    onClick={() => duplicateMutation.mutate(detail.id, { onSuccess: () => setDetail(null) })}
                  >
                    Dupliquer
                  </Button>
                  <Button
                    size="xs"
                    variant="default"
                    leftSection={<Pencil size={14} />}
                    onClick={() => {
                      setEditingTemplate(detail);
                      setDetail(null);
                      openModal();
                    }}
                  >
                    Modifier
                  </Button>
                </Group>
              </Group>
            )}
          </Stack>
        )}
      </Modal>

      <WorkoutBuilderModal
        opened={modalOpened}
        onClose={() => {
          setEditingTemplate(null);
          closeModal();
        }}
        titleLabel={
          editingTemplate
            ? `Modifier : ${editingTemplate.name}`
            : "Nouvelle séance type"
        }
        initialName={editingTemplate?.name ?? ""}
        initialSport={editingTemplate?.sport ?? "cyclisme"}
        initialDescription={editingTemplate?.description ?? ""}
        initialSteps={editingTemplate?.steps}
        saving={createMutation.isPending || updateMutation.isPending}
        onSave={(payload) => {
          if (editingTemplate) {
            updateMutation.mutate({ id: editingTemplate.id, payload });
          } else {
            createMutation.mutate(payload);
          }
        }}
      />
    </Stack>
  );
}
