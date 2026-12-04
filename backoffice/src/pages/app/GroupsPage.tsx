import { useState } from "react";
import {
  Avatar,
  Badge,
  Button,
  Group,
  Modal,
  Paper,
  Select,
  SimpleGrid,
  Stack,
  Text,
  TextInput,
  ThemeIcon,
  Title,
  Tooltip,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, Trash2, Users } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../../auth/AuthProvider";
import { ApiError, apiFetch } from "../../lib/api";
import { SPORTS, formatSportLabel, levelColor } from "../../lib/constants";
import { sportVisual } from "../../lib/sportVisual";
import type { GroupItem, OrgMember } from "../../types";
import { MultiSelect } from "../../components/ui/MultiSelect";
import { ListSkeleton } from "../../components/ui/Skeletons";
import { confirmAction } from "../../components/ui/confirm";

const MAIN_SPORTS = ["cyclisme", "course à pied", "natation", "aviron"];

const memberName = (m: OrgMember) =>
  m.first_name || m.last_name ? `${m.first_name ?? ""} ${m.last_name ?? ""}`.trim() : (m.email ?? m.uid);

const initials = (name: string) =>
  name
    .split(/[\s@.]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase())
    .join("");

const plural = (n: number, one: string, many: string) => `${n} ${n > 1 ? many : one}`;

export function GroupsPage() {
  const { activeMembership } = useAuth();
  const orgId = activeMembership?.org_id ?? "";
  const myRole = activeMembership?.role ?? "athlete";
  const isAdmin = myRole === "owner" || myRole === "admin";
  const queryClient = useQueryClient();
  const navigate = useNavigate();

  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<GroupItem | null>(null);
  const [name, setName] = useState("");
  const [sport, setSport] = useState<string | null>(null);
  const [coachUids, setCoachUids] = useState<string[]>([]);
  const [detailId, setDetailId] = useState<string | null>(null);

  const { data: groupsData } = useQuery({
    queryKey: ["groups", orgId],
    queryFn: () => apiFetch<{ groups: GroupItem[] }>(`/v1/orgs/${orgId}/groups`),
    enabled: Boolean(orgId),
  });

  const { data: membersData } = useQuery({
    queryKey: ["members", orgId],
    queryFn: () => apiFetch<{ members: OrgMember[] }>(`/v1/orgs/${orgId}/members`),
    enabled: Boolean(orgId),
  });

  const members = membersData?.members ?? [];
  const byUid = new Map(members.map((m) => [m.uid, m]));
  const athletesOf = (g: GroupItem) => members.filter((m) => m.role === "athlete" && m.group_ids?.includes(g.id));
  const coachesOf = (g: GroupItem) => g.coach_uids.map((u) => byUid.get(u)).filter((m): m is OrgMember => Boolean(m));

  const coachOptions = members
    .filter((m) => m.role === "coach" || m.role === "owner" || m.role === "admin")
    .map((m) => ({ value: m.uid, label: memberName(m) }));

  const sportOptions = [
    ...SPORTS.filter((s) => MAIN_SPORTS.includes(s.value)),
    ...SPORTS.filter((s) => !MAIN_SPORTS.includes(s.value)),
  ].map((s) => ({ value: s.value, label: s.label }));

  const openCreate = () => {
    setEditing(null);
    setName("");
    setSport(null);
    setCoachUids([]);
    setFormOpen(true);
  };

  const openEdit = (g: GroupItem) => {
    setEditing(g);
    setName(g.name);
    setSport(g.sport);
    setCoachUids(g.coach_uids);
    setDetailId(null);
    setFormOpen(true);
  };

  const saveMutation = useMutation({
    mutationFn: () =>
      apiFetch(editing ? `/v1/orgs/${orgId}/groups/${editing.id}` : `/v1/orgs/${orgId}/groups`, {
        method: editing ? "PATCH" : "POST",
        body: JSON.stringify({ name: name.trim(), sport: sport ?? "autre", coach_uids: coachUids }),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["groups", orgId] });
      queryClient.invalidateQueries({ queryKey: ["members", orgId] });
      setFormOpen(false);
      notifications.show({ color: "green", message: editing ? "Groupe modifié." : "Groupe créé." });
    },
    onError: (err) => {
      notifications.show({
        color: "red",
        message: err instanceof ApiError ? err.detail : "Enregistrement impossible.",
      });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => apiFetch(`/v1/orgs/${orgId}/groups/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["groups", orgId] });
      queryClient.invalidateQueries({ queryKey: ["members", orgId] });
      setDetailId(null);
      notifications.show({ color: "green", message: "Groupe supprimé." });
    },
    onError: (err) => {
      notifications.show({
        color: "red",
        message: err instanceof ApiError ? err.detail : "Suppression impossible.",
      });
    },
  });

  const createButton = isAdmin ? (
    <Button leftSection={<Plus size={16} />} onClick={openCreate}>
      Nouveau groupe
    </Button>
  ) : null;

  const groups = groupsData?.groups ?? [];
  const detail = groups.find((g) => g.id === detailId) ?? null;
  const detailAthletes = detail ? athletesOf(detail) : [];
  const detailCoaches = detail ? coachesOf(detail) : [];
  const detailVisual = sportVisual(detail?.sport);

  return (
    <Stack gap="md">
      <Group justify="space-between">
        <Title order={2}>Groupes</Title>
        {createButton}
      </Group>

      {!groupsData || !membersData ? (
        <Paper withBorder radius="md" p="md">
          <ListSkeleton />
        </Paper>
      ) : groups.length === 0 ? (
        <Paper withBorder radius="md" p="md">
          <Stack align="center" gap={6} py="xl">
            <ThemeIcon variant="light" size={48} radius="xl">
              <Users size={24} />
            </ThemeIcon>
            <Text fw={700}>Aucun groupe pour le moment</Text>
            <Text size="sm" c="dimmed" ta="center" maw={420}>
              Un groupe réunit des sportifs qui s&apos;entraînent ensemble (ex : U19 Route). Il sert à les retrouver
              d&apos;un coup et à leur proposer les mêmes séances.
            </Text>
            {createButton}
          </Stack>
        </Paper>
      ) : (
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="md">
          {groups.map((g) => {
            const v = sportVisual(g.sport);
            const athletes = athletesOf(g);
            const coaches = coachesOf(g);
            return (
              <Paper
                key={g.id}
                withBorder
                radius="md"
                p="md"
                className="vl-tile"
                style={{ ["--tile-accent" as string]: v.color }}
                role="button"
                tabIndex={0}
                onClick={() => setDetailId(g.id)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    setDetailId(g.id);
                  }
                }}
              >
                <Group wrap="nowrap" align="flex-start" gap="md">
                  <ThemeIcon size={46} radius="md" variant="light" style={{ color: v.color, flexShrink: 0 }}>
                    <v.icon size={24} aria-hidden />
                  </ThemeIcon>
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <Text fw={700} size="lg" truncate>
                      {g.name}
                    </Text>
                    <Text size="sm" c="dimmed">
                      {formatSportLabel(g.sport)}
                    </Text>
                  </div>
                </Group>
                <Group justify="space-between" mt="md" wrap="nowrap">
                  <Badge variant="light" size="lg" leftSection={<Users size={13} aria-hidden />}>
                    {plural(athletes.length, "sportif", "sportifs")}
                  </Badge>
                  {coaches.length > 0 ? (
                    <Avatar.Group>
                      {coaches.slice(0, 3).map((c) => (
                        <Tooltip key={c.uid} label={`Coach : ${memberName(c)}`} withArrow>
                          <Avatar size={30} radius="xl" color="blue">
                            {initials(memberName(c))}
                          </Avatar>
                        </Tooltip>
                      ))}
                      {coaches.length > 3 && (
                        <Avatar size={30} radius="xl">
                          +{coaches.length - 3}
                        </Avatar>
                      )}
                    </Avatar.Group>
                  ) : (
                    <Text size="xs" c="dimmed">
                      Pas de coach
                    </Text>
                  )}
                </Group>
              </Paper>
            );
          })}
        </SimpleGrid>
      )}

      <Modal
        opened={Boolean(detail)}
        onClose={() => setDetailId(null)}
        title={detail?.name ?? ""}
        size="md"
      >
        {detail && (
          <Stack gap="sm">
            <Group gap="xs">
              <Badge variant="light" style={{ color: detailVisual.color }} leftSection={<detailVisual.icon size={13} aria-hidden />}>
                {formatSportLabel(detail.sport)}
              </Badge>
              {detailCoaches.length > 0 ? (
                <Text size="sm" c="dimmed">
                  Coach : {detailCoaches.map(memberName).join(", ")}
                </Text>
              ) : (
                <Text size="sm" c="dimmed">
                  Pas de coach assigné
                </Text>
              )}
            </Group>

            <Text size="sm" fw={600}>
              {plural(detailAthletes.length, "sportif", "sportifs")}
            </Text>
            {detailAthletes.length === 0 ? (
              <Text size="sm" c="dimmed">
                Personne dans ce groupe pour le moment. Ajoute des sportifs depuis la page Membres (bouton Modifier).
              </Text>
            ) : (
              <Stack gap={4} mah={340} pr={4} style={{ overflowY: "auto", overflowX: "hidden" }}>
                {detailAthletes.map((a) => (
                  <Group
                    key={a.uid}
                    justify="space-between"
                    wrap="nowrap"
                    p="xs"
                    className="vl-row vl-row-bordered"
                    onClick={() => navigate(`/app/athletes/${a.uid}`)}
                  >
                    <Group gap="sm" wrap="nowrap" style={{ minWidth: 0 }}>
                      <Avatar size={32} radius="xl" color="blue">
                        {initials(memberName(a))}
                      </Avatar>
                      <div style={{ minWidth: 0 }}>
                        <Text size="sm" fw={600} truncate>
                          {memberName(a)}
                        </Text>
                        {a.level && (
                          <Badge size="xs" variant="light" color={levelColor(a.level)}>
                            {a.level}
                          </Badge>
                        )}
                      </div>
                    </Group>
                    <Button
                      size="compact-sm"
                      variant="light"
                      onClick={(e) => {
                        e.stopPropagation();
                        navigate(`/app/athletes/${a.uid}`);
                      }}
                    >
                      Détail
                    </Button>
                  </Group>
                ))}
              </Stack>
            )}

            {isAdmin && (
              <Group justify="space-between" mt={4}>
                <Button
                  color="red"
                  variant="light"
                  leftSection={<Trash2 size={15} />}
                  onClick={() =>
                    confirmAction({
                      title: `Supprimer ${detail.name}`,
                      message:
                        detailAthletes.length > 0
                          ? `Le groupe sera supprimé. Ses ${detailAthletes.length} sportifs restent dans l'organisation.`
                          : "Le groupe sera supprimé.",
                      confirmLabel: "Supprimer le groupe",
                      onConfirm: () => deleteMutation.mutate(detail.id),
                    })
                  }
                >
                  Supprimer
                </Button>
                <Button leftSection={<Pencil size={15} />} onClick={() => openEdit(detail)}>
                  Modifier
                </Button>
              </Group>
            )}
          </Stack>
        )}
      </Modal>

      <Modal
        opened={formOpen}
        onClose={() => setFormOpen(false)}
        title={editing ? `Modifier ${editing.name}` : "Nouveau groupe"}
        size="sm"
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (!sport) {
              notifications.show({ color: "yellow", message: "Choisis un sport pour ce groupe." });
              return;
            }
            saveMutation.mutate();
          }}
        >
          <Stack gap="sm">
            <TextInput
              label="Nom du groupe"
              placeholder="Ex : U19 Route"
              required
              data-autofocus
              value={name}
              onChange={(e) => setName(e.currentTarget.value)}
            />
            <Select
              label="Sport"
              placeholder="Choisir un sport"
              searchable
              value={sport}
              onChange={setSport}
              data={sportOptions}
            />
            <MultiSelect label="Coachs responsables" data={coachOptions} value={coachUids} onChange={setCoachUids} />
            <Group justify="flex-end" mt={4}>
              <Button variant="default" onClick={() => setFormOpen(false)}>
                Annuler
              </Button>
              <Button type="submit" loading={saveMutation.isPending}>
                {editing ? "Enregistrer" : "Créer le groupe"}
              </Button>
            </Group>
          </Stack>
        </form>
      </Modal>
    </Stack>
  );
}
