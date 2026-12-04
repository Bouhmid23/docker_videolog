import {
  ActionIcon,
  Alert,
  AppShell,
  Badge,
  Box,
  Burger,
  Group,
  Image,
  Indicator,
  NavLink,
  Popover,
  ScrollArea,
  Select,
  Avatar,
  Menu,
  Text,
  Button,
  Stack,
  Divider,
  UnstyledButton,
  Breadcrumbs,
  Anchor,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { useEffect } from "react";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Bell,
  LayoutDashboard,
  UsersRound,
  UserRound,
  Mail,
  ClipboardList,
  Video,
  Activity,
  Calendar,
  Dumbbell,
  TrendingUp,
  Settings,
  UserCircle,
  LogOut,
  Check,
  ChevronDown,
} from "lucide-react";
import { Outlet, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthProvider";
import { ApiError, apiFetch } from "../lib/api";
import { ROLE_LABELS } from "../lib/constants";
import type { NotificationItem, PendingInvitation } from "../types";

export function AppLayout() {
  const [opened, { toggle, close }] = useDisclosure();
  const { me, activeMembership, setActiveOrgId, refreshMe, logout } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const { data: pendingInvsData } = useQuery<{ invitations: PendingInvitation[] }>({
    queryKey: ["my-invitations", me?.uid],
    queryFn: () => apiFetch<{ invitations: PendingInvitation[] }>("/v1/me/invitations"),
    enabled: Boolean(me?.uid),
  });

  const acceptInvMutation = useMutation({
    mutationFn: (invId: string) =>
      apiFetch<{ status: string; org_id: string; role: string }>(
        `/v1/me/invitations/${invId}/accept`,
        { method: "POST" }
      ),
    onSuccess: async (res) => {
      await refreshMe();
      setActiveOrgId(res.org_id);
      queryClient.invalidateQueries({ queryKey: ["my-invitations"] });
      notifications.show({
        color: "teal",
        message: "Invitation acceptée : vous êtes maintenant rattaché à cette organisation.",
      });
    },
    onError: (err) => {
      notifications.show({
        color: "red",
        message: err instanceof ApiError ? err.detail : "Impossible d'accepter l'invitation.",
      });
    },
  });

  const declineInvMutation = useMutation({
    mutationFn: (invId: string) =>
      apiFetch(`/v1/me/invitations/${invId}/decline`, { method: "POST" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["my-invitations"] });
      notifications.show({ color: "gray", message: "Invitation refusée." });
    },
  });

  const pendingInvs = pendingInvsData?.invitations ?? [];

  const { data: notifsData } = useQuery<{ items: NotificationItem[]; unread_count: number }>({
    queryKey: ["my-notifications", me?.uid],
    queryFn: () =>
      apiFetch<{ items: NotificationItem[]; unread_count: number }>("/v1/me/notifications"),
    enabled: Boolean(me?.uid),
    refetchInterval: 30000,
  });

  const markReadMutation = useMutation({
    mutationFn: (notifId: string) =>
      apiFetch(`/v1/me/notifications/${notifId}/read`, { method: "POST" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["my-notifications"] });
    },
  });

  const markAllReadMutation = useMutation({
    mutationFn: () => apiFetch("/v1/me/notifications/read-all", { method: "POST" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["my-notifications"] });
    },
  });

  const notifItems = notifsData?.items ?? [];
  const unreadNotifs = notifsData?.unread_count ?? 0;

  const role = activeMembership?.role ?? "athlete";
  const userName = me?.user?.first_name
    ? `${me.user.first_name} ${me.user.last_name ?? ""}`.trim()
    : (me?.email ?? "Compte");
  const userInitials = (
    me?.user?.first_name
      ? `${me.user.first_name[0] ?? ""}${me.user.last_name?.[0] ?? ""}`
      : (me?.email?.[0] ?? "?")
  ).toUpperCase();
  const org = activeMembership?.organization;
  const isStaff = role === "owner" || role === "admin" || role === "coach";
  const isAdmin = role === "owner" || role === "admin";

  const { data: orgJoinReqsData } = useQuery<{ pending_count: number }>({
    queryKey: ["join-requests-pending", activeMembership?.org_id],
    queryFn: () =>
      apiFetch<{ pending_count: number }>(
        `/v1/orgs/${activeMembership?.org_id}/join-requests?status=pending`
      ),
    enabled: Boolean(activeMembership?.org_id) && isStaff,
    refetchInterval: 30000,
  });
  const pendingJoinReqCount = orgJoinReqsData?.pending_count ?? 0;

  const NAV_GROUPS = ["", "Personnes", "Planification", "Suivi", "Administration"];
  const navItems = [
    { label: "Tableau de bord", path: "/app", icon: LayoutDashboard, show: true, badge: 0, group: "" },
    {
      label: "Invitations & Demandes",
      path: "/app/invitations",
      icon: Mail,
      show: isStaff,
      badge: pendingJoinReqCount,
      group: "Personnes",
    },
    { label: "Groupes", path: "/app/groups", icon: UsersRound, show: isStaff && org?.type === "club", badge: 0, group: "Personnes" },
    { label: "Membres", path: "/app/members", icon: UserRound, show: isStaff, badge: 0, group: "Personnes" },
    { label: "Sessions", path: "/app/sessions", icon: Video, show: true, badge: 0, group: "Suivi" },
    { label: "Activités", path: "/app/activities", icon: Activity, show: true, badge: 0, group: "Suivi" },
    { label: "Calendrier", path: "/app/calendar", icon: Calendar, show: true, badge: 0, group: "Planification" },
    { label: "Séances", path: "/app/workouts", icon: Dumbbell, show: isStaff, badge: 0, group: "Planification" },
    { label: "Plans", path: "/app/plans", icon: ClipboardList, show: isStaff, badge: 0, group: "Planification" },
    { label: "Performance", path: "/app/performance", icon: TrendingUp, show: true, badge: 0, group: "Suivi" },
    { label: "Organisation", path: "/app/settings", icon: Settings, show: isAdmin, badge: 0, group: "Administration" },
  ];

  const visibleNav = navItems.filter((i) => i.show);
  const currentNav = [...visibleNav]
    .sort((a, b) => b.path.length - a.path.length)
    .find((i) => (i.path === "/app" ? location.pathname === "/app" : location.pathname.startsWith(i.path)));
  const isDetail = Boolean(currentNav) && location.pathname.replace(/\/$/, "") !== currentNav?.path;

  useEffect(() => {
    const page = location.pathname.startsWith("/app/profile")
      ? "Mon profil"
      : currentNav?.label;
    document.title = page ? `${page} — VideoLog` : "VideoLog";
  }, [location.pathname, currentNav?.label]);

  const handleNav = (path: string) => {
    navigate(path);
    close();
  };

  return (
    <>
      <a href="#vl-main" className="vl-skip">
        Aller au contenu
      </a>
    <AppShell
      header={{ height: 60 }}
      navbar={{ width: 250, breakpoint: "sm", collapsed: { mobile: !opened } }}
      padding="md"
    >
      <AppShell.Header className="vl-header-glass">
        <Group h="100%" px="md" justify="space-between">
          <Group gap="sm">
            <Burger opened={opened} onClick={toggle} hiddenFrom="sm" size="sm" />
            <Group gap={10} style={{ cursor: "pointer" }} onClick={() => handleNav("/app")}>
              <Image src="/logo.png" alt="VideoLog" h={30} w="auto" />
              <Text className="vl-display" fw={700} size="lg" c="#eef2f6">
                VIDEOLOG
              </Text>
            </Group>
            {org && (
              <Badge variant="light" color="cyan" visibleFrom="xs">
                {org.name}
              </Badge>
            )}
          </Group>
          <Group gap="sm">
            <Popover width={320} position="bottom-end" shadow="md">
              <Popover.Target>
                <Indicator
                  inline
                  label={unreadNotifs}
                  size={16}
                  color="red"
                  disabled={unreadNotifs === 0}
                >
                  <ActionIcon variant="subtle" color="gray" aria-label="Notifications">
                    <Bell size={18} />
                  </ActionIcon>
                </Indicator>
              </Popover.Target>
              <Popover.Dropdown>
                <Stack gap="xs">
                  <Group justify="space-between">
                    <Text size="sm" fw={600}>Notifications</Text>
                    {unreadNotifs > 0 && (
                      <Button
                        size="compact-xs"
                        variant="subtle"
                        onClick={() => markAllReadMutation.mutate()}
                      >
                        Tout marquer lu
                      </Button>
                    )}
                  </Group>
                  <Divider />
                  {notifItems.length === 0 ? (
                    <Text size="xs" c="dimmed" py="sm">Aucune notification.</Text>
                  ) : (
                    <ScrollArea.Autosize mah={260}>
                      <Stack gap={6}>
                        {notifItems.map((n) => (
                          <Box
                            key={n.id}
                            p="xs"
                            style={{
                              borderRadius: 6,
                              backgroundColor: n.read ? "transparent" : "rgba(24, 171, 248, 0.08)",
                              cursor: n.link ? "pointer" : "default",
                            }}
                            onClick={() => {
                              if (!n.read) markReadMutation.mutate(n.id);
                              if (n.link) {
                                if (n.org_id) setActiveOrgId(n.org_id);
                                navigate(n.link);
                              }
                            }}
                          >
                            <Text size="xs" fw={n.read ? 500 : 700}>{n.title}</Text>
                            <Text size="xs" c="dimmed" lineClamp={2}>{n.body}</Text>
                          </Box>
                        ))}
                      </Stack>
                    </ScrollArea.Autosize>
                  )}
                </Stack>
              </Popover.Dropdown>
            </Popover>
            <Menu width={260} position="bottom-end" shadow="md" withArrow>
              <Menu.Target>
                <UnstyledButton aria-label="Menu du compte" className="vl-user-trigger">
                  <Group gap={8} wrap="nowrap">
                    <Avatar size={32} radius="xl" color="cyan" variant="filled">
                      {userInitials}
                    </Avatar>
                    <Text size="sm" c="#eef2f6" fw={500} visibleFrom="sm" maw={160} truncate>
                      {userName}
                    </Text>
                    <ChevronDown size={14} color="#98a3b0" aria-hidden />
                  </Group>
                </UnstyledButton>
              </Menu.Target>
              <Menu.Dropdown>
                <Box px="sm" py={8}>
                  <Text size="sm" fw={600} truncate>
                    {userName}
                  </Text>
                  {me?.email && (
                    <Text size="xs" c="dimmed" truncate>
                      {me.email}
                    </Text>
                  )}
                  <Badge mt={6} size="sm" variant="outline" color="gray">
                    {ROLE_LABELS[role] ?? role}
                  </Badge>
                </Box>
                <Menu.Divider />
                <Menu.Item leftSection={<UserCircle size={16} />} onClick={() => handleNav("/app/profile")}>
                  Mon profil
                </Menu.Item>
                {me && me.memberships.length > 1 && (
                  <>
                    <Menu.Divider />
                    <Menu.Label>Organisation active</Menu.Label>
                    {me.memberships.map((m) => (
                      <Menu.Item
                        key={m.org_id}
                        rightSection={
                          m.org_id === activeMembership?.org_id ? <Check size={14} aria-hidden /> : null
                        }
                        onClick={() => setActiveOrgId(m.org_id)}
                      >
                        {m.organization?.name ?? m.org_id}
                      </Menu.Item>
                    ))}
                  </>
                )}
                <Menu.Divider />
                <Menu.Item color="red" leftSection={<LogOut size={16} />} onClick={logout}>
                  Se déconnecter
                </Menu.Item>
              </Menu.Dropdown>
            </Menu>
          </Group>
        </Group>
      </AppShell.Header>

      <AppShell.Navbar p="md" className="vl-navbar">
        {me && me.memberships.length > 1 && (
          <AppShell.Section mb="sm">
            <Select
              label="Organisation"
              aria-label="Changer d'organisation"
              size="sm"
              allowDeselect={false}
              checkIconPosition="right"
              value={activeMembership?.org_id ?? null}
              onChange={(v) => {
                if (v) {
                  setActiveOrgId(v);
                  close();
                }
              }}
              data={me.memberships.map((m) => ({
                value: m.org_id,
                label: m.organization?.name ?? m.org_id,
              }))}
            />
          </AppShell.Section>
        )}
        <AppShell.Section grow component={ScrollArea} mx="-md" px="md">
          <Stack gap={4}>
            {NAV_GROUPS.map((groupName) => {
              const items = navItems.filter((item) => item.show && item.group === groupName);
              if (items.length === 0) return null;
              return (
                <div key={groupName || "top"} style={{ marginTop: groupName ? 14 : 0 }}>
                  {groupName && (
                    <Text size="xs" fw={700} c="dimmed" tt="uppercase" px="sm" mb={4} style={{ letterSpacing: 0.8 }}>
                      {groupName}
                    </Text>
                  )}
                  <Stack gap={2}>
                    {items.map((item) => {
                const Icon = item.icon;
                const active =
                  item.path === "/app"
                    ? location.pathname === "/app"
                    : location.pathname.startsWith(item.path);
                return (
                  <NavLink
                    key={item.path}
                    label={item.label}
                    leftSection={<Icon size={17} />}
                    rightSection={
                      item.badge > 0 ? (
                        <Badge size="xs" circle color="blue" variant="filled">
                          {item.badge}
                        </Badge>
                      ) : undefined
                    }
                    active={active}
                    onClick={() => handleNav(item.path)}
                    style={{ borderRadius: 6 }}
                  />
                );
                    })}
                  </Stack>
                </div>
              );
            })}
          </Stack>
        </AppShell.Section>

      </AppShell.Navbar>

      <AppShell.Main bg="transparent" id="vl-main">
        {isDetail && currentNav && (
          <Breadcrumbs mb="sm" separator="›" aria-label="Fil d'Ariane">
            <Anchor size="sm" c="dimmed" component="button" type="button" onClick={() => handleNav(currentNav.path)}>
              {currentNav.label}
            </Anchor>
            <Text size="sm">Détail</Text>
          </Breadcrumbs>
        )}
        {pendingInvs.length > 0 && (
          <Stack gap="xs" mb="md">
            {pendingInvs.map((inv) => (
              <Alert
                key={inv.id}
                color="cyan"
                variant="light"
                title={`Invitation reçue : ${inv.org_name}`}
              >
                <Group justify="space-between" align="center" wrap="wrap" gap="sm">
                  <Text size="sm">
                    {inv.inviter_name ? `${inv.inviter_name} vous invite` : "Vous êtes invité(e)"} à rejoindre{" "}
                    <strong>{inv.org_name}</strong> ({inv.org_type === "solo_coach" ? "Coach" : "Club"}) en tant que{" "}
                    <strong>{ROLE_LABELS[inv.role] ?? inv.role}</strong>.
                  </Text>
                  <Group gap="xs">
                    <Button
                      size="xs"
                      color="teal"
                      loading={acceptInvMutation.isPending}
                      onClick={() => acceptInvMutation.mutate(inv.id)}
                    >
                      Accepter
                    </Button>
                    <Button
                      size="xs"
                      variant="subtle"
                      color="gray"
                      loading={declineInvMutation.isPending}
                      onClick={() => declineInvMutation.mutate(inv.id)}
                    >
                      Refuser
                    </Button>
                  </Group>
                </Group>
              </Alert>
            ))}
          </Stack>
        )}
        <Outlet />
      </AppShell.Main>
    </AppShell>
    </>
  );
}
