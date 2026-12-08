import { useEffect, useMemo, useState } from "react";
import {
  Badge,
  Button,
  Card,
  FileInput,
  Group,
  Modal,
  Select,
  Stack,
  Text,
  TextInput,
  Title,
  Tooltip,
  UnstyledButton,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, ChevronRight, Upload, Video, Watch } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../../auth/AuthProvider";
import { ApiError, apiFetch } from "../../lib/api";
import { SPORTS, formatSportLabel } from "../../lib/constants";
import { parseUtc } from "../../lib/dates";
import type { ActivitySummary, GroupItem, OrgMember } from "../../types";
import { ListSkeleton } from "../../components/ui/Skeletons";
import "./activitiesList.css";

const PAGE = 100;
const DAY_MS = 86_400_000;

function formatDuration(seconds: number): string {
  const min = Math.max(0, Math.round(seconds / 60));
  if (min < 1) return "moins d'1 min";
  if (min < 60) return `${min} min`;
  return `${Math.floor(min / 60)} h ${String(min % 60).padStart(2, "0")}`;
}

const startOfDay = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();

/** Nombre de jours entre une date et aujourd'hui (0 = aujourd'hui). */
const daysAgo = (iso: string) => Math.round((startOfDay(new Date()) - startOfDay(parseUtc(iso))) / DAY_MS);

function dayTitle(iso: string): string {
  const ago = daysAgo(iso);
  if (ago === 0) return "Aujourd'hui";
  if (ago === 1) return "Hier";
  const d = parseUtc(iso);
  const text = d.toLocaleDateString("fr-FR", {
    weekday: "long",
    day: "numeric",
    month: "long",
    // L'année n'est dite que si ce n'est pas l'année en cours.
    year: d.getFullYear() === new Date().getFullYear() ? undefined : "numeric",
  });
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Couleur du bord gauche d'une carte, pour repérer le sport d'un coup d'œil. */
function sportColor(sport: string): string {
  if (sport.startsWith("course") || sport.startsWith("trail")) return "#ff922b";
  if (sport.startsWith("cyclisme") || sport.startsWith("vélo")) return "#4dabf7";
  if (sport.startsWith("natation")) return "#22d3ee";
  if (sport.startsWith("aviron") || sport.startsWith("canoë")) return "#38d9a9";
  if (sport === "autre") return "#868e96";
  return "#b197fc";
}

const hourOf = (iso: string) => parseUtc(iso).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });

function effortOf(load: number) {
  if (load < 30) return { label: "Léger effort", color: "teal" };
  if (load < 70) return { label: "Effort moyen", color: "yellow" };
  return { label: "Gros effort", color: "red" };
}

/** Jours → entraînements : un même entraînement fait à plusieurs n'apparaît qu'une fois. */
function groupByDay(items: ActivitySummary[]) {
  const days = new Map<string, { title: string; trainings: Map<string, ActivitySummary[]> }>();
  for (const a of items) {
    const dayKey = String(startOfDay(parseUtc(a.start_time)));
    const day = days.get(dayKey) ?? { title: dayTitle(a.start_time), trainings: new Map() };
    const key = `${a.source}|${a.sport}|${a.title}`;
    day.trainings.set(key, [...(day.trainings.get(key) ?? []), a]);
    days.set(dayKey, day);
  }
  return [...days.entries()];
}

export function ActivitiesPage() {
  const { activeMembership } = useAuth();
  const orgId = activeMembership?.org_id ?? "";
  const role = activeMembership?.role ?? "athlete";
  const isStaff = role === "owner" || role === "admin" || role === "coach";
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [sportFilter, setSportFilter] = useState<string | null>(null);
  const [athleteFilter, setAthleteFilter] = useState<string | null>(null);
  const [groupFilter, setGroupFilter] = useState<string | null>(null);
  const [weeks, setWeeks] = useState(1);
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const dated = Boolean(fromDate || toDate);

  const [uploadOpened, { open: openUpload, close: closeUpload }] =
    useDisclosure(false);
  const [file, setFile] = useState<File | null>(null);
  const [uploadTitle, setUploadTitle] = useState("");
  const [uploadAthleteUid, setUploadAthleteUid] = useState<string | null>(null);

  const { data: membersData } = useQuery<{ members: OrgMember[] }>({
    queryKey: ["members", orgId, "athlete"],
    queryFn: () =>
      apiFetch<{ members: OrgMember[] }>(
        `/v1/orgs/${orgId}/members?role=athlete`
      ),
    enabled: Boolean(orgId && isStaff),
  });

  const { data: groupsData } = useQuery({
    queryKey: ["groups", orgId],
    queryFn: () => apiFetch<{ groups: GroupItem[] }>(`/v1/orgs/${orgId}/groups`),
    enabled: Boolean(orgId && isStaff),
  });

  const { data, isLoading, hasNextPage, isFetchingNextPage, fetchNextPage } = useInfiniteQuery({
    queryKey: ["activities", orgId, "by-day", sportFilter, athleteFilter, fromDate, toDate],
    initialPageParam: 0,
    queryFn: ({ pageParam }) => {
      const params = new URLSearchParams({ limit: String(PAGE), offset: String(pageParam) });
      if (sportFilter) params.set("sport", sportFilter);
      if (athleteFilter) params.set("uid", athleteFilter);
      if (fromDate) params.set("from", fromDate);
      if (toDate) params.set("to", toDate);
      return apiFetch<{ items: ActivitySummary[]; total: number }>(`/v1/orgs/${orgId}/activities?${params}`);
    },
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce((n, p) => n + p.items.length, 0);
      return last.items.length && loaded < last.total ? loaded : undefined;
    },
    enabled: Boolean(orgId),
  });

  const uploadMutation = useMutation({
    mutationFn: async () => {
      if (!file) throw new Error("Sélectionnez un fichier .fit, .gpx ou .tcx.");
      const form = new FormData();
      form.append("file", file);
      if (uploadTitle.trim()) form.append("title", uploadTitle.trim());
      if (uploadAthleteUid) form.append("athlete_uid", uploadAthleteUid);

      return apiFetch<{ activity: ActivitySummary }>(
        `/v1/orgs/${orgId}/activities/upload`,
        {
          method: "POST",
          body: form,
        }
      );
    },
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["activities", orgId] });
      closeUpload();
      setFile(null);
      setUploadTitle("");
      notifications.show({
        color: "teal",
        message: "Activité importée et analysée.",
      });
      navigate(`/app/activities/${res.activity.id}`);
    },
    onError: (err) => {
      notifications.show({
        color: "red",
        message:
          err instanceof ApiError
            ? err.detail
            : err instanceof Error
            ? err.message
            : "Erreur lors de l'import.",
      });
    },
  });

  const memberOptions = (membersData?.members ?? []).map((m) => ({
    value: m.uid,
    label:
      `${m.first_name ?? ""} ${m.last_name ?? ""}`.trim() ||
      m.email ||
      m.uid,
  }));

  const items = useMemo(() => {
    const all = data?.pages.flatMap((p) => p.items) ?? [];
    if (!groupFilter) return all;
    const inGroup = new Set(
      (membersData?.members ?? []).filter((m) => m.group_ids.includes(groupFilter)).map((m) => m.uid),
    );
    return all.filter((a) => inGroup.has(a.uid));
  }, [data, groupFilter, membersData]);

  // Avec des dates choisies, on montre toute la période ; sinon les derniers jours.
  const visible = dated ? items : items.filter((a) => daysAgo(a.start_time) < weeks * 7);
  const older = dated ? undefined : items.find((a) => daysAgo(a.start_time) >= weeks * 7);

  // La période affichée n'est complète que si tout ce qu'elle contient est chargé.
  useEffect(() => {
    if (!older && hasNextPage && !isFetchingNextPage) void fetchNextPage();
  }, [older, hasNextPage, isFetchingNextPage, fetchNextPage]);

  return (
    <Stack gap="md">
      <Group justify="space-between" align="center" wrap="wrap">
        <Group gap="xs">
          <Activity size={24} color="#18abf8" />
          <Title order={2}>Activités</Title>
        </Group>
        <Tooltip label="Fichiers .fit, .gpx ou .tcx">
          <Button leftSection={<Upload size={16} />} onClick={openUpload}>
            Importer un fichier de montre
          </Button>
        </Tooltip>
      </Group>

      <Text size="sm" c="dimmed">
        Une activité, c&apos;est l&apos;entraînement d&apos;un sportif et ses résultats. Pour le direct en groupe, voir{" "}
        <Link to="/app/sessions">Sessions</Link>.
      </Text>

      <Group gap="sm" wrap="wrap">
        {isStaff && (groupsData?.groups.length ?? 0) > 0 && (
          <Select
            aria-label="Filtrer par groupe"
            placeholder="Tous les groupes"
            clearable
            value={groupFilter}
            onChange={(v) => {
              setGroupFilter(v);
              setWeeks(1);
            }}
            data={groupsData?.groups.map((g) => ({ value: g.id, label: g.name })) ?? []}
            style={{ width: 230 }}
          />
        )}
        <Select
          placeholder="Tous les sports"
          clearable
          searchable
          value={sportFilter}
          onChange={setSportFilter}
          data={SPORTS}
          style={{ width: 230 }}
        />
        {isStaff && memberOptions.length > 0 && (
          <Select
            placeholder="Tous les athlètes"
            clearable
            searchable
            value={athleteFilter}
            onChange={setAthleteFilter}
            data={memberOptions}
            style={{ width: 240 }}
          />
        )}
        <Group gap={6} wrap="nowrap">
          <Text size="sm">Du</Text>
          <TextInput type="date" aria-label="Date de début" value={fromDate} max={toDate || undefined} onChange={(e) => setFromDate(e.currentTarget.value)} />
          <Text size="sm">au</Text>
          <TextInput type="date" aria-label="Date de fin" value={toDate} min={fromDate || undefined} onChange={(e) => setToDate(e.currentTarget.value)} />
          {dated && (
            <Button
              variant="subtle"
              size="compact-sm"
              onClick={() => {
                setFromDate("");
                setToDate("");
              }}
            >
              Effacer
            </Button>
          )}
        </Group>
      </Group>

      {isLoading ? (
        <ListSkeleton />
      ) : items.length === 0 && !hasNextPage ? (
        <Text p="lg" c="dimmed" ta="center">
          {sportFilter || athleteFilter || groupFilter || dated
            ? "Aucune activité pour ce choix."
            : "Aucune activité. Clôturez une session ou importez un fichier de montre."}
        </Text>
      ) : (
        <Stack gap="lg">
          {visible.length === 0 && (
            <Text size="sm" c="dimmed">
              Aucune activité ces {weeks * 7} derniers jours.
            </Text>
          )}
          {groupByDay(visible).map(([dayKey, day]) => (
            <Stack key={dayKey} gap="xs">
              <Title order={4} className={`vl-day-title${day.title === "Aujourd'hui" ? " today" : ""}`}>
                {day.title}
              </Title>
              {[...day.trainings.entries()].map(([key, list]) => {
                const first = list[0];
                const live = first.source === "live";
                return (
                  <Card key={key} withBorder radius="md" p="sm" style={{ borderLeft: `4px solid ${sportColor(first.sport)}` }}>
                    <Group justify="space-between" wrap="nowrap" mb={4}>
                      <Group gap="xs">
                        <Text fw={600} size="sm">
                          {first.title}
                        </Text>
                        <Badge size="xs" variant="light" color="cyan">
                          {first.sport === "autre" ? "Sport non précisé" : formatSportLabel(first.sport)}
                        </Badge>
                      </Group>
                      <Group gap={4} wrap="nowrap" c="dimmed">
                        {live ? <Video size={14} aria-hidden /> : <Watch size={14} aria-hidden />}
                        <Text size="xs">{live ? "Session en direct, avec vidéo" : "Importé d'une montre"}</Text>
                      </Group>
                    </Group>
                    {list.map((a) => {
                      const load = a.metrics?.tss;
                      const effort = load != null ? effortOf(load) : null;
                      return (
                        <UnstyledButton
                          key={a.id}
                          className="vl-act-row"
                          onClick={() => navigate(`/app/activities/${a.id}`)}
                        >
                          <Group gap="sm" wrap="nowrap">
                            <Text size="sm" fw={600} w={48}>
                              {hourOf(a.start_time)}
                            </Text>
                            <Text size="sm" style={{ flex: 1, minWidth: 0 }} truncate>
                              {isStaff ? a.athlete_name || a.uid : "Voir les résultats"}
                            </Text>
                            <Text size="sm" c="dimmed" w={80}>
                              {formatDuration(a.duration_s)}
                            </Text>
                            <Text size="sm" c="dimmed" w={70}>
                              {a.distance_m >= 100 ? `${(a.distance_m / 1000).toFixed(1).replace(".", ",")} km` : ""}
                            </Text>
                            <Group w={120} justify="flex-end">
                              {effort && (
                                <Tooltip label={`Charge d'entraînement : ${Math.round(load!)}`}>
                                  <Badge variant="light" color={effort.color}>
                                    {effort.label}
                                  </Badge>
                                </Tooltip>
                              )}
                            </Group>
                            <ChevronRight size={16} aria-hidden />
                          </Group>
                        </UnstyledButton>
                      );
                    })}
                  </Card>
                );
              })}
            </Stack>
          ))}
          {older && (
            <Button variant="default" onClick={() => setWeeks(Math.floor(daysAgo(older.start_time) / 7) + 1)}>
              Voir plus ancien
            </Button>
          )}
        </Stack>
      )}

      <Modal
        opened={uploadOpened}
        onClose={closeUpload}
        title="Importer une activité (.fit, .gpx, .tcx)"
      >
        <Stack gap="sm">
          <FileInput
            label="Fichier d'activité"
            placeholder="Choisir un fichier .fit, .gpx ou .tcx"
            accept=".fit,.gpx,.tcx"
            value={file}
            onChange={setFile}
            required
          />
          <TextInput
            label="Titre (optionnel)"
            placeholder="Ex : Sortie seuil 2x20'"
            value={uploadTitle}
            onChange={(e) => setUploadTitle(e.currentTarget.value)}
          />
          {isStaff && memberOptions.length > 0 && (
            <Select
              label="Athlète (optionnel, vous-même par défaut)"
              clearable
              searchable
              value={uploadAthleteUid}
              onChange={setUploadAthleteUid}
              data={memberOptions}
            />
          )}
          <Group justify="flex-end" mt="md">
            <Button variant="default" onClick={closeUpload}>
              Annuler
            </Button>
            <Button
              onClick={() => uploadMutation.mutate()}
              loading={uploadMutation.isPending}
              disabled={!file}
            >
              Importer
            </Button>
          </Group>
        </Stack>
      </Modal>
    </Stack>
  );
}
