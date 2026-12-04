import { useEffect, useState } from "react";
import {
  Alert,
  Avatar,
  Badge,
  Button,
  Collapse,
  CopyButton,
  Group,
  Modal,
  Paper,
  Select,
  Stack,
  Tabs,
  Text,
  Textarea,
  TextInput,
  ThemeIcon,
  Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, ChevronDown, ChevronUp, Copy, Mail, RefreshCw, UserCheck, UserPlus, X } from "lucide-react";
import { useSearchParams } from "react-router-dom";
import { useAuth } from "../../auth/AuthProvider";
import { ApiError, apiFetch } from "../../lib/api";
import { ROLE_COLORS, ROLE_LABELS, formatSportLabel, levelColor } from "../../lib/constants";
import { parseUtc } from "../../lib/dates";
import { InviteModal } from "../../components/members/InviteModal";
import type { GroupItem, InvitationItem, JoinRequestItem } from "../../types";
import { MultiSelect } from "../../components/ui/MultiSelect";
import { confirmAction } from "../../components/ui/confirm";

const INV_STATUS_COLOR: Record<string, string> = {
  pending: "blue",
  accepted: "green",
  revoked: "gray",
  expired: "orange",
  declined: "red",
};

const INV_STATUS_LABEL: Record<string, string> = {
  pending: "En attente",
  accepted: "Acceptée",
  revoked: "Révoquée",
  expired: "Expirée",
  declined: "Refusée",
};

const REQ_STATUS_COLOR: Record<string, string> = {
  pending: "blue",
  approved: "teal",
  rejected: "red",
  cancelled: "gray",
};

const REQ_STATUS_LABEL: Record<string, string> = {
  pending: "En attente",
  approved: "Acceptée",
  rejected: "Refusée",
  cancelled: "Annulée",
};

function ageFromBirthDate(raw?: string | null): number | null {
  if (!raw) return null;
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return null;
  const now = new Date();
  let age = now.getFullYear() - d.getFullYear();
  const beforeBirthday =
    now.getMonth() < d.getMonth() || (now.getMonth() === d.getMonth() && now.getDate() < d.getDate());
  if (beforeBirthday) age -= 1;
  return age >= 0 && age < 120 ? age : null;
}

const DAY = 86_400_000;
const shortDate = (iso: string) =>
  parseUtc(iso).toLocaleDateString("fr-FR", { day: "numeric", month: "short" });

function ago(iso: string): string {
  const startOf = (t: Date) => new Date(t.getFullYear(), t.getMonth(), t.getDate()).getTime();
  const d = Math.round((startOf(new Date()) - startOf(parseUtc(iso))) / DAY);
  if (d <= 0) return "aujourd'hui";
  if (d === 1) return "hier";
  return `il y a ${d} jours`;
}

function expiry(iso: string): { text: string; color: string } {
  const d = Math.ceil((parseUtc(iso).getTime() - Date.now()) / DAY);
  if (d <= 0) return { text: "Lien expiré", color: "red" };
  if (d === 1) return { text: "Expire demain", color: "orange" };
  if (d <= 2) return { text: `Expire dans ${d} jours`, color: "orange" };
  return { text: `Expire dans ${d} jours`, color: "dimmed" };
}

const initials = (name: string) =>
  name
    .split(/[\s@.]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase())
    .join("");

function Empty({ icon, title, text, action }: { icon: React.ReactNode; title: string; text: string; action?: React.ReactNode }) {
  return (
    <Stack align="center" gap={6} py="xl">
      <ThemeIcon variant="light" size={48} radius="xl">
        {icon}
      </ThemeIcon>
      <Text fw={700}>{title}</Text>
      <Text size="sm" c="dimmed" ta="center" maw={380}>
        {text}
      </Text>
      {action}
    </Stack>
  );
}

function HistoryToggle({ open, onToggle, count }: { open: boolean; onToggle: () => void; count: number }) {
  return (
    <Button
      variant="subtle"
      color="gray"
      size="compact-sm"
      onClick={onToggle}
      rightSection={open ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
    >
      Historique ({count})
    </Button>
  );
}

export function InvitationsPage() {
  const { activeMembership } = useAuth();
  const orgId = activeMembership?.org_id ?? "";
  const orgType = activeMembership?.organization?.type ?? "club";
  const myRole = activeMembership?.role ?? "athlete";
  const isAdmin = myRole === "owner" || myRole === "admin";
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();

  const initialTab = searchParams.get("tab") === "requests" ? "requests" : "invitations";
  const [activeTab, setActiveTab] = useState<string>(initialTab);
  const [copiedUrl, setCopiedUrl] = useState<string | null>(null);
  const [inviteOpen, setInviteOpen] = useState(false);
  const [reqHistoryOpen, setReqHistoryOpen] = useState(false);
  const [invHistoryOpen, setInvHistoryOpen] = useState(false);

  const [approveTarget, setApproveTarget] = useState<JoinRequestItem | null>(null);
  const [approveRole, setApproveRole] = useState<"athlete" | "coach">("athlete");
  const [approveGroups, setApproveGroups] = useState<string[]>([]);
  const [approveNote, setApproveNote] = useState("");

  const [rejectTarget, setRejectTarget] = useState<JoinRequestItem | null>(null);
  const [rejectNote, setRejectNote] = useState("");

  useEffect(() => {
    const paramTab = searchParams.get("tab");
    if (paramTab === "requests" || paramTab === "invitations") {
      setActiveTab(paramTab);
    }
  }, [searchParams]);

  const { data: invsData } = useQuery({
    queryKey: ["invitations", orgId],
    queryFn: () =>
      apiFetch<{ invitations: InvitationItem[] }>(`/v1/orgs/${orgId}/invitations`),
    enabled: Boolean(orgId),
  });

  const { data: reqsData } = useQuery({
    queryKey: ["join-requests", orgId],
    queryFn: () =>
      apiFetch<{ join_requests: JoinRequestItem[]; count: number; pending_count: number }>(
        `/v1/orgs/${orgId}/join-requests`
      ),
    enabled: Boolean(orgId),
  });

  const { data: groupsData } = useQuery({
    queryKey: ["groups", orgId],
    queryFn: () => apiFetch<{ groups: GroupItem[] }>(`/v1/orgs/${orgId}/groups`),
    enabled: Boolean(orgId) && orgType === "club",
  });

  const groupOptions =
    groupsData?.groups.map((g) => ({
      value: g.id,
      label: `${g.name} (${formatSportLabel(g.sport)})`,
    })) ?? [];

  const resendMutation = useMutation({
    mutationFn: (invId: string) =>
      apiFetch<{ email_sent: boolean; invite_url: string | null }>(
        `/v1/orgs/${orgId}/invitations/${invId}/resend`,
        { method: "POST" }
      ),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["invitations", orgId] });
      if (res.invite_url) {
        setCopiedUrl(res.invite_url);
      } else {
        notifications.show({ color: "green", message: "Invitation renvoyée." });
      }
    },
    onError: (err) => {
      notifications.show({
        color: "red",
        message: err instanceof ApiError ? err.detail : "Renvoi impossible.",
      });
    },
  });

  const revokeMutation = useMutation({
    mutationFn: (invId: string) =>
      apiFetch(`/v1/orgs/${orgId}/invitations/${invId}`, { method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["invitations", orgId] });
      notifications.show({ color: "green", message: "Invitation révoquée." });
    },
  });

  const approveMutation = useMutation({
    mutationFn: () =>
      apiFetch(`/v1/orgs/${orgId}/join-requests/${approveTarget?.id}/approve`, {
        method: "POST",
        body: JSON.stringify({
          role: approveRole,
          group_ids: orgType === "club" ? approveGroups : [],
          decision_note: approveNote.trim() || null,
        }),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["join-requests", orgId] });
      queryClient.invalidateQueries({ queryKey: ["join-requests-pending", orgId] });
      queryClient.invalidateQueries({ queryKey: ["members", orgId] });
      queryClient.invalidateQueries({ queryKey: ["invitations", orgId] });
      setApproveTarget(null);
      notifications.show({
        color: "teal",
        message: "Demande acceptée : le membre a été ajouté à l'organisation.",
      });
    },
    onError: (err) => {
      notifications.show({
        color: "red",
        message: err instanceof ApiError ? err.detail : "Impossible d'accepter la demande.",
      });
    },
  });

  const rejectMutation = useMutation({
    mutationFn: () =>
      apiFetch(`/v1/orgs/${orgId}/join-requests/${rejectTarget?.id}/reject`, {
        method: "POST",
        body: JSON.stringify({
          decision_note: rejectNote.trim() || null,
        }),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["join-requests", orgId] });
      queryClient.invalidateQueries({ queryKey: ["join-requests-pending", orgId] });
      setRejectTarget(null);
      notifications.show({ color: "gray", message: "Demande d'adhésion refusée." });
    },
    onError: (err) => {
      notifications.show({
        color: "red",
        message: err instanceof ApiError ? err.detail : "Impossible de refuser la demande.",
      });
    },
  });

  const pendingReqCount = reqsData?.pending_count ?? 0;

  const openApproveModal = (req: JoinRequestItem) => {
    setApproveTarget(req);
    setApproveRole("athlete");
    setApproveGroups(req.requested_group_id ? [req.requested_group_id] : []);
    setApproveNote("");
  };

  const openRejectModal = (req: JoinRequestItem) => {
    setRejectTarget(req);
    setRejectNote("");
  };

  const formatApplicantName = (req: JoinRequestItem) => {
    const fn = req.applicant?.first_name ?? "";
    const ln = req.applicant?.last_name ?? "";
    const full = `${fn} ${ln}`.trim();
    return full || req.applicant?.email || req.uid;
  };

  const requests = reqsData?.join_requests ?? [];
  const pendingReqs = requests.filter((r) => r.status === "pending");
  const doneReqs = requests.filter((r) => r.status !== "pending");
  const invitations = invsData?.invitations ?? [];
  const openInvs = invitations.filter((i) => i.status === "pending" || i.status === "expired");
  const doneInvs = invitations.filter((i) => i.status !== "pending" && i.status !== "expired");
  const pendingInvCount = invitations.filter((i) => i.status === "pending").length;

  const inviteButton = (
    <Button leftSection={<UserPlus size={16} />} onClick={() => setInviteOpen(true)}>
      Inviter
    </Button>
  );

  const rowStyle = { cursor: "default" } as const;

  const requestCard = (req: JoinRequestItem) => {
    const name = formatApplicantName(req);
    const age = ageFromBirthDate(req.applicant?.athlete_profile?.birth_date);
    const level = req.applicant?.athlete_profile?.level;
    return (
      <Paper key={req.id} withBorder radius="md" p="md" className="vl-row vl-row-bordered" style={rowStyle}>
        <Group align="flex-start" wrap="nowrap" gap="md">
          <Avatar src={req.applicant?.photo_url ?? undefined} color="blue" radius="xl" size={44}>
            {initials(name)}
          </Avatar>
          <Stack gap={6} style={{ flex: 1, minWidth: 0 }}>
            <Group gap="xs" wrap="wrap">
              <Text fw={700}>{name}</Text>
              {age !== null && age < 18 && (
                <Badge color="orange" variant="light">
                  Mineur · {age} ans
                </Badge>
              )}
              {age !== null && age >= 18 && (
                <Text size="xs" c="dimmed">
                  {age} ans
                </Text>
              )}
              <Text size="xs" c="dimmed">
                · demandé {ago(req.created_at)} ({shortDate(req.created_at)})
              </Text>
            </Group>
            {req.applicant?.email && (
              <Text size="xs" c="dimmed">
                {req.applicant.email}
              </Text>
            )}
            <Group gap={6} wrap="wrap">
              {req.requested_sports.map((s) => (
                <Badge key={s} size="sm" color="cyan" variant="light">
                  {formatSportLabel(s)}
                </Badge>
              ))}
              {level && (
                <Badge size="sm" color={levelColor(level)} variant="light">
                  {level}
                </Badge>
              )}
              {req.requested_group_name && (
                <Badge size="sm" color="grape" variant="light">
                  Groupe : {req.requested_group_name}
                </Badge>
              )}
              {req.target_coach_name && (
                <Badge size="sm" color="gray" variant="light">
                  Coach : {req.target_coach_name}
                </Badge>
              )}
            </Group>
            {req.message ? (
              <Text
                size="sm"
                fs="italic"
                lineClamp={4}
                pl="sm"
                style={{ borderLeft: "3px solid var(--vl-cyan, #18abf8)" }}
              >
                « {req.message} »
              </Text>
            ) : (
              <Text size="xs" c="dimmed">
                Pas de message.
              </Text>
            )}
          </Stack>
          {req.status === "pending" && (
            <Stack gap={6} style={{ flexShrink: 0 }}>
              <Button size="sm" color="teal" leftSection={<UserCheck size={15} />} onClick={() => openApproveModal(req)}>
                Accepter
              </Button>
              <Button size="sm" color="red" variant="light" leftSection={<X size={15} />} onClick={() => openRejectModal(req)}>
                Refuser
              </Button>
            </Stack>
          )}
        </Group>
      </Paper>
    );
  };

  const historyReqRow = (req: JoinRequestItem) => (
    <Group key={req.id} justify="space-between" wrap="nowrap" p="xs" className="vl-row" style={rowStyle}>
      <Group gap="sm" wrap="nowrap" style={{ minWidth: 0 }}>
        <Avatar color="gray" radius="xl" size={28}>
          {initials(formatApplicantName(req))}
        </Avatar>
        <Text size="sm" fw={600} truncate>
          {formatApplicantName(req)}
        </Text>
        {req.decision_note && (
          <Text size="xs" c="dimmed" truncate>
            « {req.decision_note} »
          </Text>
        )}
      </Group>
      <Group gap="sm" wrap="nowrap" style={{ flexShrink: 0 }}>
        <Text size="xs" c="dimmed">
          {shortDate(req.decided_at ?? req.created_at)}
        </Text>
        <Badge color={REQ_STATUS_COLOR[req.status] ?? "gray"} variant="light">
          {REQ_STATUS_LABEL[req.status] ?? req.status}
        </Badge>
      </Group>
    </Group>
  );

  const invitationRow = (inv: InvitationItem, withActions: boolean) => {
    const ex = expiry(inv.expires_at);
    return (
      <Group
        key={inv.id}
        justify="space-between"
        wrap="wrap"
        gap="sm"
        p="sm"
        className="vl-row vl-row-bordered"
        style={rowStyle}
      >
        <Group gap="sm" wrap="nowrap" style={{ minWidth: 0 }}>
          <ThemeIcon variant="light" color={INV_STATUS_COLOR[inv.status] ?? "gray"} size={36} radius="xl">
            <Mail size={17} aria-hidden />
          </ThemeIcon>
          <div style={{ minWidth: 0 }}>
            <Text size="sm" fw={600} truncate>
              {inv.email}
            </Text>
            <Text size="xs" c="dimmed">
              Envoyée le {shortDate(inv.created_at)}
              {inv.status === "pending" || inv.status === "expired" ? (
                <>
                  {" · "}
                  <Text span size="xs" c={ex.color} fw={ex.color === "dimmed" ? 400 : 600}>
                    {ex.text}
                  </Text>
                </>
              ) : null}
            </Text>
          </div>
        </Group>
        <Group gap="xs" wrap="nowrap">
          <Badge color={ROLE_COLORS[inv.role] ?? "gray"} variant="light">
            {ROLE_LABELS[inv.role] ?? inv.role}
          </Badge>
          <Badge color={INV_STATUS_COLOR[inv.status] ?? "gray"} variant="light">
            {INV_STATUS_LABEL[inv.status] ?? inv.status}
          </Badge>
          {withActions && (inv.status === "pending" || inv.status === "expired") && (
            <Button
              size="compact-sm"
              variant="light"
              leftSection={<RefreshCw size={14} />}
              loading={resendMutation.isPending && resendMutation.variables === inv.id}
              onClick={() => resendMutation.mutate(inv.id)}
            >
              Renvoyer
            </Button>
          )}
          {withActions && inv.status === "pending" && (
            <Button
              size="compact-sm"
              color="red"
              variant="light"
              leftSection={<X size={14} />}
              onClick={() =>
                confirmAction({
                  title: "Révoquer l'invitation",
                  message: `Le lien envoyé à ${inv.email} ne fonctionnera plus.`,
                  confirmLabel: "Révoquer",
                  onConfirm: () => revokeMutation.mutate(inv.id),
                })
              }
            >
              Révoquer
            </Button>
          )}
        </Group>
      </Group>
    );
  };

  return (
    <Stack gap="md">
      <Group justify="space-between">
        <Title order={2}>Invitations &amp; demandes</Title>
        {inviteButton}
      </Group>

      <Tabs
        value={activeTab}
        onChange={(v) => {
          if (v) {
            setActiveTab(v);
            setSearchParams({ tab: v }, { replace: true });
          }
        }}
      >
        <Tabs.List mb="md">
          <Tabs.Tab
            value="requests"
            leftSection={<UserPlus size={15} />}
            rightSection={
              pendingReqCount > 0 ? (
                <Badge size="xs" circle color="blue" variant="filled">
                  {pendingReqCount}
                </Badge>
              ) : null
            }
          >
            Demandes
          </Tabs.Tab>
          <Tabs.Tab
            value="invitations"
            leftSection={<Mail size={15} />}
            rightSection={
              pendingInvCount > 0 ? (
                <Badge size="xs" circle color="gray" variant="filled">
                  {pendingInvCount}
                </Badge>
              ) : null
            }
          >
            Invitations envoyées
          </Tabs.Tab>
        </Tabs.List>

        <Tabs.Panel value="requests">
          <Stack gap="sm">
            <Text size="sm" c="dimmed">
              Des sportifs demandent à rejoindre ton organisation depuis l&apos;application mobile. Accepte ou refuse leur
              demande.
            </Text>
            {pendingReqs.length > 0 ? (
              pendingReqs.map(requestCard)
            ) : (
              <Paper withBorder radius="md" p="md">
                <Empty
                  icon={<UserCheck size={24} />}
                  title="Aucune demande en attente"
                  text="Quand un sportif demandera à te rejoindre depuis l'application, sa demande apparaîtra ici. Tu peux aussi inviter quelqu'un par e-mail."
                  action={inviteButton}
                />
              </Paper>
            )}
            {doneReqs.length > 0 && (
              <div>
                <HistoryToggle
                  open={reqHistoryOpen}
                  onToggle={() => setReqHistoryOpen((o) => !o)}
                  count={doneReqs.length}
                />
                <Collapse in={reqHistoryOpen}>
                  <Paper withBorder radius="md" p="xs" mt="xs">
                    <Stack gap={2}>{doneReqs.map(historyReqRow)}</Stack>
                  </Paper>
                </Collapse>
              </div>
            )}
          </Stack>
        </Tabs.Panel>

        <Tabs.Panel value="invitations">
          <Stack gap="sm">
            <Text size="sm" c="dimmed">
              Les personnes que tu as invitées par e-mail. Le lien est valable 7 jours.
            </Text>
            {openInvs.length > 0 ? (
              openInvs.map((inv) => invitationRow(inv, true))
            ) : (
              <Paper withBorder radius="md" p="md">
                <Empty
                  icon={<Mail size={24} />}
                  title="Aucune invitation en cours"
                  text="Invite un sportif ou un coach par e-mail : il recevra un lien pour rejoindre ton organisation."
                  action={inviteButton}
                />
              </Paper>
            )}
            {doneInvs.length > 0 && (
              <div>
                <HistoryToggle
                  open={invHistoryOpen}
                  onToggle={() => setInvHistoryOpen((o) => !o)}
                  count={doneInvs.length}
                />
                <Collapse in={invHistoryOpen}>
                  <Stack gap="xs" mt="xs">
                    {doneInvs.map((inv) => invitationRow(inv, false))}
                  </Stack>
                </Collapse>
              </div>
            )}
          </Stack>
        </Tabs.Panel>
      </Tabs>

      <InviteModal opened={inviteOpen} onClose={() => setInviteOpen(false)} />

      <Modal
        opened={Boolean(approveTarget)}
        onClose={() => setApproveTarget(null)}
        title={approveTarget ? `Accepter ${formatApplicantName(approveTarget)}` : "Accepter la demande"}
        size="sm"
      >
        <Stack>
          {approveTarget && (
            <Text size="sm">
              Accepter <strong>{formatApplicantName(approveTarget)}</strong> dans
              l'organisation.
            </Text>
          )}
          {isAdmin && orgType === "club" && (
            <Select
              label="Rôle attribué"
              value={approveRole}
              onChange={(v) => setApproveRole((v as "athlete" | "coach") ?? "athlete")}
              data={[
                { value: "athlete", label: "Athlète" },
                { value: "coach", label: "Coach" },
              ]}
            />
          )}
          {orgType === "club" && (
            <MultiSelect
              label="Groupes assignés"
              placeholder="Sélectionner un ou plusieurs groupes"
              data={groupOptions}
              value={approveGroups}
              onChange={setApproveGroups}
            />
          )}
          <Textarea
            label="Message de bienvenue (optionnel)"
            placeholder="Ex : Bienvenue au club ! Rendez-vous mardi pour la séance home-trainer."
            value={approveNote}
            onChange={(e) => setApproveNote(e.currentTarget.value)}
            maxLength={500}
          />
          <Group justify="flex-end">
            <Button variant="subtle" onClick={() => setApproveTarget(null)}>
              Annuler
            </Button>
            <Button
              color="teal"
              loading={approveMutation.isPending}
              onClick={() => approveMutation.mutate()}
            >
              Confirmer l'adhésion
            </Button>
          </Group>
        </Stack>
      </Modal>

      <Modal
        opened={Boolean(rejectTarget)}
        onClose={() => setRejectTarget(null)}
        title={rejectTarget ? `Refuser ${formatApplicantName(rejectTarget)}` : "Refuser la demande"}
        size="sm"
      >
        <Stack>
          {rejectTarget && (
            <Text size="sm">
              Refuser la demande de{" "}
              <strong>{formatApplicantName(rejectTarget)}</strong>.
            </Text>
          )}
          <Textarea
            label="Motif du refus (optionnel)"
            placeholder="Ex : Effectif complet pour cette saison."
            value={rejectNote}
            onChange={(e) => setRejectNote(e.currentTarget.value)}
            maxLength={500}
          />
          <Group justify="flex-end">
            <Button variant="subtle" onClick={() => setRejectTarget(null)}>
              Annuler
            </Button>
            <Button
              color="red"
              loading={rejectMutation.isPending}
              onClick={() => rejectMutation.mutate()}
            >
              Refuser la demande
            </Button>
          </Group>
        </Stack>
      </Modal>

      <Modal
        opened={Boolean(copiedUrl)}
        onClose={() => setCopiedUrl(null)}
        title="Nouveau lien d'invitation"
        size="sm"
      >
        <Stack>
          <Alert color="blue">
            Copiez ce nouveau lien pour le transmettre au destinataire.
          </Alert>
          <TextInput value={copiedUrl ?? ""} readOnly />
          <CopyButton value={copiedUrl ?? ""}>
            {({ copied, copy }) => (
              <Button
                color={copied ? "teal" : "blue"}
                leftSection={copied ? <Check size={16} /> : <Copy size={16} />}
                onClick={copy}
              >
                {copied ? "Lien copié" : "Copier le lien"}
              </Button>
            )}
          </CopyButton>
        </Stack>
      </Modal>
    </Stack>
  );
}
