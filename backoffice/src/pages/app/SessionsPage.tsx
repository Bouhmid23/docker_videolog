import { useState } from "react";
import {
  ActionIcon,
  Badge,
  Button,
  CopyButton,
  Group,
  Menu,
  Modal,
  Paper,
  Select,
  Stack,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Copy, MoreHorizontal, Play, Plus, UserPlus, Video, XCircle } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../../auth/AuthProvider";
import { ApiError, apiFetch } from "../../lib/api";
import type { GroupItem, OrgMember, SessionItem } from "../../types";
import { MultiSelect } from "../../components/ui/MultiSelect";
import { DataTable } from "../../components/ui/DataTable";
import { ListSkeleton } from "../../components/ui/Skeletons";
import { confirmAction } from "../../components/ui/confirm";
import type { ColumnDef } from "@tanstack/react-table";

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

  const createMutation = useMutation({
    mutationFn: () =>
      apiFetch(`/v1/orgs/${orgId}/sessions`, {
        method: "POST",
        body: JSON.stringify({
          title: title.trim(),
          group_id: groupId,
          participant_uids: participantUids,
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

  type SessionRow = NonNullable<typeof sessionsData>["sessions"][number];
  const columns: ColumnDef<SessionRow, unknown>[] = [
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
    {
      id: "room",
      header: "Identifiant room (mobile)",
      accessorFn: (s) => s.room_name,
      cell: ({ row }) => (
        <Group gap="xs">
          <Text size="xs" ff="monospace">
            {row.original.room_name}
          </Text>
          <CopyButton value={row.original.room_name}>
            {({ copied, copy }) => (
              <ActionIcon
                aria-label="Copier le nom de la room"
                size="sm"
                variant="subtle"
                color={copied ? "teal" : "gray"}
                onClick={(e) => {
                  e.stopPropagation();
                  copy();
                }}
              >
                {copied ? <Check size={14} /> : <Copy size={14} />}
              </ActionIcon>
            )}
          </CopyButton>
        </Group>
      ),
    },
    {
      id: "participants",
      header: "Participants",
      accessorFn: (s) => (s.participant_uids ?? []).filter((u) => u !== s.owner_uid).length,
    },
    {
      id: "status",
      header: "Statut",
      accessorFn: (s) => (s.finished ? "Terminée" : s.joinable === false ? "Expirée" : s.recording ? "Enregistrement" : "Active"),
      cell: ({ row }) => {
        const s = row.original;
        return s.finished ? (
          <Badge color="gray">Terminée</Badge>
        ) : s.joinable === false ? (
          <Badge color="orange">Expirée</Badge>
        ) : s.recording ? (
          <Badge color="red">Enregistrement</Badge>
        ) : (
          <Badge color="green">Active</Badge>
        );
      },
    },
    {
      id: "actions",
      header: "Actions",
      enableSorting: false,
      enableHiding: false,
      cell: ({ row }) => {
        const s = row.original;
        return (
          <Group gap="xs" wrap="nowrap" onClick={(e) => e.stopPropagation()}>
            {!s.finished && s.joinable !== false && (
              <Button
                size="xs"
                variant="filled"
                color="cyan"
                leftSection={<Video size={14} />}
                component="a"
                href={`/app/live/${encodeURIComponent(s.room_name)}`}
                target="_blank"
                rel="noreferrer"
              >
                Rejoindre
              </Button>
            )}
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
          </Group>
        );
      },
    },
  ];

  return (
    <Stack gap="md">
      <Group justify="space-between">
        <Title order={2}>Sessions</Title>
        {canCreate && (
          <Button leftSection={<Plus size={16} />} onClick={open}>
            Nouvelle session
          </Button>
        )}
      </Group>

      <Paper withBorder radius="md" p={sessionsData && sessionsData.sessions.length === 0 ? "md" : 0}>
        {!sessionsData ? (
          <ListSkeleton rows={3} />
        ) : sessionsData.sessions.length ? (
          <DataTable
            data={sessionsData.sessions}
            columns={columns}
            searchPlaceholder="Rechercher une session"
            onRowClick={(s) => navigate(`/app/sessions/${s.room_name}`)}
          />
        ) : (
          <Text size="sm" c="dimmed">
            Aucune session disponible.
          </Text>
        )}
      </Paper>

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
            {orgType === "club" && (
              <Select
                label="Groupe (optionnel)"
                clearable
                value={groupId}
                onChange={setGroupId}
                data={
                  groupsData?.groups.map((g) => ({ value: g.id, label: g.name })) ?? []
                }
              />
            )}
            <MultiSelect
              label="Participants"
              description="Vous participez automatiquement en tant qu'organisateur."
              placeholder="Sélectionnez les athlètes et coachs"
              data={memberOptions}
              value={participantUids}
              onChange={setParticipantUids}
            />
            <Button type="submit" loading={createMutation.isPending}>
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
