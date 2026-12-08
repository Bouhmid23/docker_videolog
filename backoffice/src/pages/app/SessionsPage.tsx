import { useState } from "react";
import {
  ActionIcon,
  Badge,
  Button,
  Group,
  Menu,
  Modal,
  Paper,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Text,
  TextInput,
  Title,
  Tooltip,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MoreHorizontal, Play, Plus, UserPlus, Video, XCircle } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../../auth/AuthProvider";
import { ApiError, apiFetch } from "../../lib/api";
import { parseUtc } from "../../lib/dates";
import type { GroupItem, OrgMember, SessionItem } from "../../types";
import { MultiSelect } from "../../components/ui/MultiSelect";
import { DataTable } from "../../components/ui/DataTable";
import { ListSkeleton } from "../../components/ui/Skeletons";
import { confirmAction } from "../../components/ui/confirm";
import type { ColumnDef } from "@tanstack/react-table";

const pad = (n: number) => String(n).padStart(2, "0");
const dayKey = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const hourOf = (d: Date) => d.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
const longDay = (d: Date) => d.toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" });

/** Moment d'une session : l'heure prévue, sinon celle de sa création. */
const whenOf = (s: SessionItem) => {
  const iso = s.scheduled_at ?? s.created_at;
  return iso ? parseUtc(iso) : new Date(0);
};

export function SessionsPage() {
  const navigate = useNavigate();
  const { activeMembership, me } = useAuth();
  const myUid = me?.uid ?? "";
  const orgId = activeMembership?.org_id ?? "";
  const orgType = activeMembership?.organization?.type ?? "club";
  const role = activeMembership?.role ?? "athlete";
  const canCreate = role === "owner" || role === "admin" || role === "coach";
  const queryClient = useQueryClient();

  const [opened, { open, close }] = useDisclosure(false);
  const [title, setTitle] = useState("");
  const [groupId, setGroupId] = useState<string | null>(null);
  const [participantUids, setParticipantUids] = useState<string[]>([]);
  const [editSession, setEditSession] = useState<SessionItem | null>(null);
  const [editUids, setEditUids] = useState<string[]>([]);
  const [mode, setMode] = useState<"group" | "people">("group");
  const [day, setDay] = useState("");
  const [time, setTime] = useState("");
  const [filterGroup, setFilterGroup] = useState<string | null>(null);
  const [filterAthlete, setFilterAthlete] = useState<string | null>(null);

  const openCreate = () => {
    const now = new Date();
    setDay(dayKey(now));
    setTime(`${pad(now.getHours())}:${pad(now.getMinutes())}`);
    open();
  };

  const { data: sessionsData } = useQuery({
    queryKey: ["sessions", orgId],
    queryFn: () =>
      apiFetch<{ sessions: SessionItem[] }>(`/v1/orgs/${orgId}/sessions`),
    enabled: Boolean(orgId),
  });

  const { data: groupsData } = useQuery({
    queryKey: ["groups", orgId],
    queryFn: () => apiFetch<{ groups: GroupItem[] }>(`/v1/orgs/${orgId}/groups`),
    enabled: Boolean(orgId && canCreate && orgType === "club"),
  });

  const { data: membersData } = useQuery({
    queryKey: ["members", orgId],
    queryFn: () => apiFetch<{ members: OrgMember[] }>(`/v1/orgs/${orgId}/members`),
    enabled: Boolean(orgId && canCreate),
  });

  // Un coach sans club n'a pas de groupes : il choisit les personnes.
  const byGroup = orgType === "club" && mode === "group";
  const groupSize = membersData?.members.filter((m) => m.uid !== myUid && groupId && m.group_ids.includes(groupId)).length ?? 0;
  const nothingChosen = byGroup ? !groupId || groupSize === 0 : participantUids.length === 0;

  const createMutation = useMutation({
    mutationFn: () =>
      apiFetch(`/v1/orgs/${orgId}/sessions`, {
        method: "POST",
        body: JSON.stringify({
          title: title.trim(),
          // Soit un groupe (le serveur inscrit ses membres), soit des personnes.
          group_id: byGroup ? groupId : null,
          participant_uids: byGroup ? [] : participantUids,
          scheduled_at: new Date(`${day}T${time}:00`).toISOString(),
        }),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["sessions", orgId] });
      setTitle("");
      setGroupId(null);
      setParticipantUids([]);
      close();
      notifications.show({ color: "green", message: "Session créée." });
    },
    onError: (err) => {
      notifications.show({
        color: "red",
        message: err instanceof ApiError ? err.detail : "Création impossible.",
      });
    },
  });

  const finishMutation = useMutation({
    mutationFn: (roomName: string) =>
      apiFetch(`/v1/orgs/${orgId}/sessions/${encodeURIComponent(roomName)}/finish`, { method: "POST" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["sessions", orgId] });
      notifications.show({ color: "green", message: "Session clôturée : plus personne n'est dans la salle." });
    },
    onError: (err) => {
      notifications.show({
        color: "red",
        message: err instanceof ApiError ? err.detail : "Clôture impossible.",
      });
    },
  });

  const participantsMutation = useMutation({
    mutationFn: () => {
      if (!editSession) return Promise.resolve(null);
      const before = editSession.participant_uids.filter((u) => u !== editSession.owner_uid);
      return apiFetch(`/v1/orgs/${orgId}/sessions/${encodeURIComponent(editSession.room_name)}/participants`, {
        method: "PATCH",
        body: JSON.stringify({
          add: editUids.filter((u) => !before.includes(u)),
          remove: before.filter((u) => !editUids.includes(u)),
        }),
      });
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["sessions", orgId] });
      setEditSession(null);
      notifications.show({ color: "green", message: "Participants mis à jour." });
    },
    onError: (err) => {
      notifications.show({
        color: "red",
        message: err instanceof ApiError ? err.detail : "Mise à jour impossible.",
      });
    },
  });

  const canManage = (s: SessionItem) =>
    !s.finished && (role === "owner" || role === "admin" || (role === "coach" && s.owner_uid === myUid));

  const memberOptions =
    membersData?.members
      .filter((m) => m.uid !== myUid)
      .map((m) => ({
      value: m.uid,
      label:
        m.first_name || m.last_name
          ? `${m.first_name ?? ""} ${m.last_name ?? ""}`.trim()
          : m.email ?? m.uid,
    })) ?? [];

  const athletes = membersData?.members.filter((m) => m.role === "athlete") ?? [];
  const athleteOptions = memberOptions.filter((o) => athletes.some((a) => a.uid === o.value));
  const groups = groupsData?.groups ?? [];

  const countOf = (s: SessionItem) => (s.participant_uids ?? []).filter((u) => u !== s.owner_uid).length;
  const countLabel = (s: SessionItem) => `${countOf(s)} participant${countOf(s) > 1 ? "s" : ""}`;
  /** Ligne des cartes : pour qui, puis le nombre (sauf s'il est déjà dit). */
  const audience = (s: SessionItem) => {
    if (!canCreate) return countLabel(s);
    const who = forWhom(s);
    // Un seul inscrit sans groupe : son nom suffit.
    return s.group_id ? `${who} · ${countLabel(s)}` : who;
  };

  const forWhom = (s: SessionItem) => {
    const group = groups.find((g) => g.id === s.group_id);
    if (group) return group.name;
    const uids = (s.participant_uids ?? []).filter((u) => u !== s.owner_uid);
    if (uids.length === 0) return "Aucun sportif";
    if (uids.length === 1) return memberOptions.find((o) => o.value === uids[0])?.label ?? "1 participant";
    return athletes.length && uids.every((u) => athletes.some((a) => a.uid === u))
      ? `${uids.length} sportifs`
      : `${uids.length} participants`;
  };

  const all = sessionsData?.sessions ?? [];
  const shown = all.filter(
    (s) =>
      (!filterGroup || s.group_id === filterGroup) &&
      (!filterAthlete || (s.participant_uids ?? []).includes(filterAthlete)),
  );
  const today = dayKey(new Date());
  const isToday = (s: SessionItem) => dayKey(whenOf(s)) === today || (!s.finished && s.count > 0);
  const byTime = (a: SessionItem, b: SessionItem) => whenOf(a).getTime() - whenOf(b).getTime();
  const todays = shown.filter(isToday).sort(byTime);
  const upcoming = shown.filter((s) => !isToday(s) && dayKey(whenOf(s)) > today).sort(byTime);
  const past = shown.filter((s) => !isToday(s) && dayKey(whenOf(s)) < today);

  const canJoin = (s: SessionItem) => !s.finished && s.joinable !== false;

  const statusBadge = (s: SessionItem) =>
    s.finished ? (
      <Badge color="gray">Terminée</Badge>
    ) : s.joinable === false ? (
      <Tooltip label="L'heure prévue est passée et personne n'est connecté.">
        <Badge color="orange">Expirée</Badge>
      </Tooltip>
    ) : s.recording ? (
      <Badge color="red">Enregistrement</Badge>
    ) : null;

  const joinButton = (s: SessionItem, size: "xs" | "md") => (
    <Button
      size={size}
      color="cyan"
      leftSection={<Video size={size === "xs" ? 14 : 18} />}
      component="a"
      href={`/app/live/${encodeURIComponent(s.room_name)}`}
      target="_blank"
      rel="noreferrer"
    >
      Rejoindre
    </Button>
  );

  const actionsMenu = (s: SessionItem) => (
    <Menu position="bottom-start" shadow="md">
      <Menu.Target>
        <ActionIcon variant="default" aria-label="Autres actions">
          <MoreHorizontal size={16} />
        </ActionIcon>
      </Menu.Target>
      <Menu.Dropdown>
        <Menu.Item leftSection={<Play size={14} />} onClick={() => navigate(`/app/sessions/${s.room_name}`)}>
          Consulter
        </Menu.Item>
        {canManage(s) && (
          <Menu.Item
            leftSection={<UserPlus size={14} />}
            onClick={() => {
              setEditSession(s);
              setEditUids(s.participant_uids.filter((u) => u !== s.owner_uid));
            }}
          >
            Participants
          </Menu.Item>
        )}
        {canManage(s) && (
          <>
            <Menu.Divider />
            <Menu.Item
              color="red"
              leftSection={<XCircle size={14} />}
              onClick={() =>
                confirmAction({
                  title: "Clôturer la session",
                  message:
                    "La session est fermée pour tous : plus personne ne peut la rejoindre et elle est convertie en activités. Cette action est définitive.",
                  confirmLabel: "Clôturer la session",
                  onConfirm: () => finishMutation.mutate(s.room_name),
                })
              }
            >
              Clôturer
            </Menu.Item>
          </>
        )}
      </Menu.Dropdown>
    </Menu>
  );

  const columns: ColumnDef<SessionItem, unknown>[] = [
    {
      id: "date",
      header: "Date",
      accessorFn: (s) => whenOf(s).toISOString(),
      cell: ({ row }) => (
        <Text size="sm">
          {whenOf(row.original).toLocaleDateString("fr-FR", { day: "numeric", month: "short", year: "numeric" })}
          {" · "}
          {hourOf(whenOf(row.original))}
        </Text>
      ),
    },
    {
      id: "title",
      header: "Titre",
      accessorFn: (s) => s.title || s.room_name,
      cell: ({ row }) => (
        <Text size="sm" fw={500}>
          {row.original.title || row.original.room_name}
        </Text>
      ),
    },
    ...(canCreate ? [{ id: "for", header: "Pour qui", accessorFn: forWhom } as ColumnDef<SessionItem, unknown>] : []),
    { id: "participants", header: "Participants", accessorFn: countOf },
    {
      id: "status",
      header: "Statut",
      accessorFn: (s) => (s.finished ? "Terminée" : s.joinable === false ? "Expirée" : "Active"),
      cell: ({ row }) => statusBadge(row.original) ?? <Badge color="green">Active</Badge>,
    },
    {
      id: "actions",
      header: "Actions",
      enableSorting: false,
      enableHiding: false,
      cell: ({ row }) => (
        <Group gap="xs" wrap="nowrap" onClick={(e) => e.stopPropagation()}>
          {canJoin(row.original) && joinButton(row.original, "xs")}
          {actionsMenu(row.original)}
        </Group>
      ),
    },
  ];

  return (
    <Stack gap="md">
      <Group justify="space-between">
        <Title order={2}>Sessions</Title>
        {canCreate && (
          <Button leftSection={<Plus size={16} />} onClick={openCreate}>
            Nouvelle session
          </Button>
        )}
      </Group>

      {canCreate && all.length > 0 && (
        <Group gap="sm">
          {groups.length > 0 && (
            <Select
              aria-label="Filtrer par groupe"
              placeholder="Tous les groupes"
              clearable
              value={filterGroup}
              onChange={setFilterGroup}
              data={groups.map((g) => ({ value: g.id, label: g.name }))}
            />
          )}
          <Select
            aria-label="Filtrer par sportif"
            placeholder="Tous les sportifs"
            clearable
            searchable
            value={filterAthlete}
            onChange={setFilterAthlete}
            data={athleteOptions}
          />
        </Group>
      )}

      {!sessionsData ? (
        <ListSkeleton rows={3} />
      ) : (
        <>
          <Title order={4}>Aujourd'hui</Title>
          {todays.length === 0 ? (
            <Text size="sm" c="dimmed">
              {filterGroup || filterAthlete
                ? "Aucune session aujourd'hui pour ce choix."
                : canCreate
                  ? "Aucune session aujourd'hui. « Nouvelle session » permet d'en préparer une."
                  : "Aucune session aujourd'hui. Votre coach vous ajoutera à la prochaine."}
            </Text>
          ) : (
            <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }}>
              {todays.map((s) => (
                <Paper key={s.room_name} withBorder radius="md" p="md">
                  <Stack gap="xs" h="100%" justify="space-between">
                    <Group justify="space-between" wrap="nowrap" align="flex-start">
                      <div>
                        <Text fw={600}>{s.title || s.room_name}</Text>
                        <Text size="sm" c="dimmed">
                          {dayKey(whenOf(s)) === today ? hourOf(whenOf(s)) : `Depuis ${longDay(whenOf(s))}`}
                          {` · ${audience(s)}`}
                        </Text>
                      </div>
                      {actionsMenu(s)}
                    </Group>
                    <Group justify="space-between">
                      {canJoin(s) ? joinButton(s, "md") : <span />}
                      {statusBadge(s)}
                    </Group>
                  </Stack>
                </Paper>
              ))}
            </SimpleGrid>
          )}

          {upcoming.length > 0 && (
            <>
              <Title order={4}>À venir</Title>
              <Paper withBorder radius="md" p="sm">
                <Stack gap="xs">
                  {upcoming.map((s) => (
                    <Group key={s.room_name} justify="space-between" wrap="nowrap">
                      <div>
                        <Text size="sm" fw={500}>
                          {s.title || s.room_name}
                        </Text>
                        <Text size="xs" c="dimmed">
                          {longDay(whenOf(s))} à {hourOf(whenOf(s))}
                          {` · ${audience(s)}`}
                        </Text>
                      </div>
                      {actionsMenu(s)}
                    </Group>
                  ))}
                </Stack>
              </Paper>
            </>
          )}

          {past.length > 0 && (
            <>
              <Title order={4}>Passées</Title>
              <Paper withBorder radius="md">
                <DataTable
                  data={past}
                  columns={columns}
                  initialSorting={[{ id: "date", desc: true }]}
                  searchPlaceholder="Rechercher une session"
                  onRowClick={(s) => navigate(`/app/sessions/${s.room_name}`)}
                />
              </Paper>
            </>
          )}
        </>
      )}

      <Modal opened={opened} onClose={close} title="Nouvelle session">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            createMutation.mutate();
          }}
        >
          <Stack>
            <TextInput
              label="Titre de la séance"
              placeholder="Ex : Sortie seuil mardi"
              required
              value={title}
              onChange={(e) => setTitle(e.currentTarget.value)}
            />
            <Group grow>
              <TextInput label="Jour" type="date" required value={day} onChange={(e) => setDay(e.currentTarget.value)} />
              <TextInput label="Heure" type="time" required value={time} onChange={(e) => setTime(e.currentTarget.value)} />
            </Group>
            {orgType === "club" && (
              <SegmentedControl
                fullWidth
                value={mode}
                onChange={(v) => {
                  setMode(v as "group" | "people");
                  setGroupId(null);
                  setParticipantUids([]);
                }}
                data={[
                  { value: "group", label: "Un groupe" },
                  { value: "people", label: "Des participants" },
                ]}
              />
            )}
            {byGroup ? (
              <Select
                label="Groupe"
                description={
                  groupId
                    ? `${groupSize} participant${groupSize > 1 ? "s" : ""} inscrit${groupSize > 1 ? "s" : ""}, en plus de vous.`
                    : "Tous les membres du groupe seront inscrits."
                }
                placeholder="Choisissez un groupe"
                value={groupId}
                onChange={setGroupId}
                data={groupsData?.groups.map((g) => ({ value: g.id, label: g.name })) ?? []}
              />
            ) : (
              <MultiSelect
                label="Participants"
                description="Vous participez automatiquement en tant qu'organisateur."
                placeholder="Sélectionnez les athlètes et coachs"
                data={memberOptions}
                value={participantUids}
                onChange={setParticipantUids}
              />
            )}
            <Button type="submit" loading={createMutation.isPending} disabled={nothingChosen}>
              Créer la session
            </Button>
          </Stack>
        </form>
      </Modal>

      <Modal
        opened={editSession !== null}
        onClose={() => setEditSession(null)}
        title={`Participants — ${editSession?.title || editSession?.room_name || ""}`}
      >
        <Stack>
          <MultiSelect
            label="Participants"
            description="L'organisateur reste toujours dans la session."
            placeholder="Sélectionnez les athlètes et coachs"
            data={memberOptions}
            value={editUids}
            onChange={setEditUids}
          />
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setEditSession(null)}>
              Annuler
            </Button>
            <Button onClick={() => participantsMutation.mutate()} loading={participantsMutation.isPending}>
              Enregistrer
            </Button>
          </Group>
        </Stack>
      </Modal>
    </Stack>
  );
}
