import { useEffect, useState } from "react";
import { Alert, Button, CopyButton, Group, Modal, Select, Stack, TextInput } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Copy } from "lucide-react";
import { useAuth } from "../../auth/AuthProvider";
import { ApiError, apiFetch } from "../../lib/api";
import type { GroupItem } from "../../types";
import { MultiSelect } from "../ui/MultiSelect";

/** Fenêtre « Inviter un membre », partagée par les pages Membres et Invitations. */
export function InviteModal({ opened, onClose }: { opened: boolean; onClose: () => void }) {
  const { activeMembership } = useAuth();
  const orgId = activeMembership?.org_id ?? "";
  const orgType = activeMembership?.organization?.type ?? "club";
  const myRole = activeMembership?.role ?? "athlete";
  const isAdmin = myRole === "owner" || myRole === "admin";
  const queryClient = useQueryClient();

  const [email, setEmail] = useState("");
  const [role, setRole] = useState<"athlete" | "coach">("athlete");
  const [groups, setGroups] = useState<string[]>([]);
  const [link, setLink] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (opened) {
      setEmail("");
      setRole("athlete");
      setGroups([]);
      setLink(null);
      setError(null);
    }
  }, [opened]);

  const { data: groupsData } = useQuery({
    queryKey: ["groups", orgId],
    queryFn: () => apiFetch<{ groups: GroupItem[] }>(`/v1/orgs/${orgId}/groups`),
    enabled: Boolean(orgId) && orgType === "club",
  });
  const groupOptions = groupsData?.groups.map((g) => ({ value: g.id, label: g.name })) ?? [];

  const mutation = useMutation({
    mutationFn: () =>
      apiFetch<{ email_sent: boolean; invite_url: string | null }>(`/v1/orgs/${orgId}/invitations`, {
        method: "POST",
        body: JSON.stringify({ email: email.trim(), role, group_ids: groups }),
      }),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["invitations", orgId] });
      setError(null);
      if (res.invite_url) {
        setLink(res.invite_url);
      } else {
        notifications.show({ color: "green", message: `Invitation envoyée par e-mail à ${email}` });
        onClose();
      }
    },
    onError: (err) => {
      setError(err instanceof ApiError ? err.detail : "Impossible de créer l'invitation.");
    },
  });

  return (
    <Modal opened={opened} onClose={onClose} title="Inviter un membre" size="sm">
      {link ? (
        <Stack gap="sm">
          <Alert color="blue" title="Lien d'invitation prêt">
            Aucun serveur SMTP n'est configuré. Copiez ce lien et transmettez-le à la personne invitée (valable 7
            jours).
          </Alert>
          <TextInput value={link} readOnly />
          <Group justify="space-between">
            <CopyButton value={link}>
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
            <Button variant="subtle" onClick={onClose}>
              Fermer
            </Button>
          </Group>
        </Stack>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            mutation.mutate();
          }}
        >
          <Stack gap="sm">
            {error && <Alert color="red">{error}</Alert>}
            <TextInput
              label="Adresse e-mail"
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.currentTarget.value)}
            />
            {isAdmin && orgType === "club" && (
              <Select
                label="Rôle"
                value={role}
                onChange={(v) => setRole((v as "athlete" | "coach") ?? "athlete")}
                data={[
                  { value: "athlete", label: "Athlète" },
                  { value: "coach", label: "Coach" },
                ]}
              />
            )}
            {orgType === "club" && (
              <MultiSelect
                label="Groupes"
                placeholder="Sélectionner des groupes"
                data={groupOptions}
                value={groups}
                onChange={setGroups}
              />
            )}
            <Group justify="flex-end" mt={4}>
              <Button variant="default" onClick={onClose}>
                Annuler
              </Button>
              <Button type="submit" loading={mutation.isPending}>
                Créer l&apos;invitation
              </Button>
            </Group>
          </Stack>
        </form>
      )}
    </Modal>
  );
}
