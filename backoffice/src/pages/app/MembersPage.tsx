import { useState } from "react";
import {
  ActionIcon,
  Anchor,
  Badge,
  Button,
  Group,
  Modal,
  Paper,
  Select,
  Stack,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Trash2, UserPlus } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../../auth/AuthProvider";
import { ApiError, apiFetch } from "../../lib/api";
import { ROLE_COLORS, ROLE_LABELS, formatSportLabel, levelColor } from "../../lib/constants";
import type { ColumnDef } from "@tanstack/react-table";
import { DataTable } from "../../components/ui/DataTable";
import { ListSkeleton } from "../../components/ui/Skeletons";
import type { GroupItem, MemberRole, OrgMember } from "../../types";
import { InviteModal } from "../../components/members/InviteModal";
import { MultiSelect } from "../../components/ui/MultiSelect";
import { confirmAction } from "../../components/ui/confirm";

export function MembersPage() {
  const { activeMembership } = useAuth();
  const orgId = activeMembership?.org_id ?? "";
  const orgType = activeMembership?.organization?.type ?? "club";
  const myRole = activeMembership?.role ?? "athlete";
  const isAdmin = myRole === "owner" || myRole === "admin";
  const queryClient = useQueryClient();
  const navigate = useNavigate();

  const [roleFilter, setRoleFilter] = useState<string | null>(null);
  const [groupFilter, setGroupFilter] = useState<string | null>(null);

  const [inviteOpen, { open: openInvite, close: closeInvite }] = useDisclosure(false);

  const [editMember, setEditMember] = useState<OrgMember | null>(null);
  const [editRole, setEditRole] = useState<MemberRole>("athlete");
  const [editGroups, setEditGroups] = useState<string[]>([]);

  const { data: membersData } = useQuery({
    queryKey: ["members", orgId, roleFilter, groupFilter],
    queryFn: () => {
      const params = new URLSearchParams();
      if (roleFilter) params.set("role", roleFilter);
      if (groupFilter) params.set("group_id", groupFilter);
      const qs = params.toString() ? `?${params.toString()}` : "";
      return apiFetch<{ members: OrgMember[] }>(`/v1/orgs/${orgId}/members${qs}`);
    },
    enabled: Boolean(orgId),
  });

  const { data: groupsData } = useQuery({
    queryKey: ["groups", orgId],
    queryFn: () => apiFetch<{ groups: GroupItem[] }>(`/v1/orgs/${orgId}/groups`),
    enabled: Boolean(orgId),
  });

  const groupOptions =
    groupsData?.groups.map((g) => ({ value: g.id, label: g.name })) ?? [];

  const updateMemberMutation = useMutation({
    mutationFn: () =>
      apiFetch(`/v1/orgs/${orgId}/members/${editMember?.uid}`, {
        method: "PATCH",
        body: JSON.stringify({
          role: editMember?.role === "owner" ? undefined : editRole,
          group_ids: editGroups,
        }),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["members", orgId] });
      setEditMember(null);
      notifications.show({ color: "green", message: "Membre mis à jour." });
    },
    onError: (err) => {
      notifications.show({
        color: "red",
        message: err instanceof ApiError ? err.detail : "Erreur lors de la mise à jour.",
      });
    },
  });

  const removeMutation = useMutation({
    mutationFn: (uid: string) =>
      apiFetch(`/v1/orgs/${orgId}/members/${uid}`, { method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["members", orgId] });
      notifications.show({ color: "green", message: "Membre retiré." });
    },
    onError: (err) => {
      notifications.show({
        color: "red",
        message: err instanceof ApiError ? err.detail : "Suppression impossible.",
      });
    },
  });

  const groupNames = new Map((groupsData?.groups ?? []).map((g) => [g.id, g.name]));

  const memberName = (m: OrgMember) =>
    m.first_name || m.last_name ? `${m.first_name ?? ""} ${m.last_name ?? ""}`.trim() : (m.email ?? m.uid);

  const columns: ColumnDef<OrgMember, unknown>[] = [
    {
      id: "name",
      header: "Nom",
      accessorFn: (m) => memberName(m),
      cell: ({ row }) =>
        row.original.role === "athlete" ? (
          <Anchor component={Link} to={`/app/athletes/${row.original.uid}`} fw={500} style={{ whiteSpace: "nowrap" }}>
            {memberName(row.original)}
          </Anchor>
        ) : (
          <Text size="sm" fw={500} style={{ whiteSpace: "nowrap" }}>
            {memberName(row.original)}
          </Text>
        ),
    },
    {
      id: "email",
      header: "E-mail",
      accessorFn: (m) => m.email ?? "—",
      cell: ({ row }) => (
        <Text size="sm" maw={220} truncate title={row.original.email ?? undefined}>
          {row.original.email ?? "—"}
        </Text>
      ),
    },
    {
      id: "role",
      header: "Rôle",
      accessorFn: (m) => ROLE_LABELS[m.role] ?? m.role,
      cell: ({ row }) => <Badge variant="light" color={ROLE_COLORS[row.original.role] ?? "gray"}>
          {ROLE_LABELS[row.original.role] ?? row.original.role}
        </Badge>,
    },
    {
      id: "groups",
      header: "Groupes",
      enableSorting: false,
      accessorFn: (m) =>
        (m.group_ids ?? [])
          .map((id) => groupNames.get(id) ?? "")
          .filter(Boolean)
          .join(" "),
      cell: ({ row }) => {
        const names = (row.original.group_ids ?? [])
          .map((id) => groupNames.get(id))
          .filter((n): n is string => Boolean(n));
        if (names.length === 0) {
          return (
            <Text size="xs" c="dimmed">
              Aucun groupe
            </Text>
          );
        }
        return (
          <Group gap={4} wrap="nowrap">
            {names.slice(0, 2).map((n) => (
              <Badge key={n} color="grape" variant="light">
                {n}
              </Badge>
            ))}
            {names.length > 2 && (
              <Tooltip label={names.slice(2).join(", ")} withArrow>
                <Badge color="gray" variant="light">
                  +{names.length - 2}
                </Badge>
              </Tooltip>
            )}
          </Group>
        );
      },
    },
    {
      id: "sports",
      header: "Profil / Sports",
      enableSorting: false,
      accessorFn: (m) =>
        m.role !== "athlete" && m.coach_profile?.sports?.length
          ? m.coach_profile.sports.map((s) => formatSportLabel(s.sport)).join(" ")
          : m.has_athlete_profile
            ? formatSportLabel(m.sport ?? "")
            : "",
      cell: ({ row }) => {
        const m = row.original;
        return m.role !== "athlete" && m.coach_profile?.sports && m.coach_profile.sports.length > 0 ? (
          <Group gap={4} wrap="wrap">
            {m.coach_profile.sports.map((s) => (
              <Badge key={s.sport} color={levelColor(s.level)} variant="light">
                {formatSportLabel(s.sport)} · {s.level}
              </Badge>
            ))}
          </Group>
        ) : m.has_athlete_profile ? (
          m.sport ? (
            <Badge color={levelColor(m.level)} variant="light">
              {formatSportLabel(m.sport)}
              {m.level ? ` · ${m.level}` : ""}
            </Badge>
          ) : (
            <Badge color="gray" variant="outline">
              Sport non renseigné
            </Badge>
          )
        ) : (
          <Badge color="gray" variant="outline">
            Profil non renseigné
          </Badge>
        );
      },
    },
    {
      id: "actions",
      header: "Actions",
      enableSorting: false,
      enableHiding: false,
      cell: ({ row }) => {
        const m = row.original;
        return (
          <Group gap="xs" wrap="nowrap" onClick={(e) => e.stopPropagation()}>
            {orgType === "club" && (
              <Button
                size="compact-sm"
                variant="light"
                leftSection={<Pencil size={13} />}
                onClick={() => {
                  setEditMember(m);
                  setEditRole(m.role);
                  setEditGroups(m.group_ids);
                }}
              >
                Modifier
              </Button>
            )}
            {m.role !== "owner" && (
              <ActionIcon
                aria-label="Retirer ce membre"
                color="red"
                variant="light"
                size="md"
                onClick={() =>
                  confirmAction({
                    title: "Retirer ce membre",
                    message: "Le membre perdra l'accès à l'organisation.",
                    confirmLabel: "Retirer le membre",
                    onConfirm: () => removeMutation.mutate(m.uid),
                  })
                }
              >
                <Trash2 size={15} />
              </ActionIcon>
            )}
          </Group>
        );
      },
    },
  ];
  const visibleColumns = columns.filter(
    (c) => (isAdmin || c.id !== "actions") && (orgType === "club" || c.id !== "groups")
  );

  return (
    <Stack gap="md">
      <Group justify="space-between">
        <Title order={2}>Membres</Title>
        <Button leftSection={<UserPlus size={16} />} onClick={openInvite}>
          Inviter
        </Button>
      </Group>

      <Paper withBorder radius="md" p={0}>
        {!membersData ? (
          <ListSkeleton />
        ) : (
          <DataTable
            data={membersData.members}
            columns={visibleColumns}
            searchPlaceholder="Rechercher un membre"
            pageSize={10}
            minWidth={560}
            onRowClick={(m) => {
              if (m.role === "athlete") navigate(`/app/athletes/${m.uid}`);
            }}
            toolbar={
              <>
                <Select
                  size="xs"
                  w={160}
                  aria-label="Filtrer par rôle"
                  placeholder="Tous les rôles"
                  clearable
                  value={roleFilter}
                  onChange={setRoleFilter}
                  data={[
                    { value: "owner", label: "Propriétaire" },
                    { value: "admin", label: "Administrateur" },
                    { value: "coach", label: "Coach" },
                    { value: "athlete", label: "Athlète" },
                  ]}
                />
                {orgType === "club" && (
                  <Select
                    size="xs"
                    w={160}
                    aria-label="Filtrer par groupe"
                    placeholder="Tous les groupes"
                    clearable
                    value={groupFilter}
                    onChange={setGroupFilter}
                    data={groupOptions}
                  />
                )}
              </>
            }
            initialSorting={[{ id: "name", desc: false }]}
          />
        )}
      </Paper>

      <InviteModal opened={inviteOpen} onClose={closeInvite} />

      <Modal
        opened={Boolean(editMember)}
        onClose={() => setEditMember(null)}
        title={editMember ? memberName(editMember) : "Modifier le membre"}
        size="sm"
      >
        <Stack gap="sm">
          {editMember?.email && (
            <Text size="sm" c="dimmed" mt={-4}>
              {editMember.email}
            </Text>
          )}
          {editMember?.role !== "owner" && orgType === "club" && (
            <Select
              label="Rôle"
              value={editRole}
              onChange={(v) => setEditRole((v as MemberRole) ?? "athlete")}
              data={[
                { value: "admin", label: "Administrateur" },
                { value: "coach", label: "Coach" },
                { value: "athlete", label: "Athlète" },
              ]}
            />
          )}
          {orgType === "club" && (
            <MultiSelect
              label="Groupes"
              data={groupOptions}
              value={editGroups}
              onChange={setEditGroups}
            />
          )}
          <Group justify="flex-end" mt={4}>
            <Button variant="default" onClick={() => setEditMember(null)}>
              Annuler
            </Button>
            <Button onClick={() => updateMemberMutation.mutate()} loading={updateMemberMutation.isPending}>
              Enregistrer
            </Button>
          </Group>
        </Stack>
      </Modal>
    </Stack>
  );
}
