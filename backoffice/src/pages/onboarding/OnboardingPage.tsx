import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Alert,
  Button,
  Checkbox,
  Badge,
  Container,
  Group,
  MultiSelect,
  Paper,
  SegmentedControl,
  Stack,
  Switch,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { Navigate, useNavigate } from "react-router-dom";
import { useAuth } from "../../auth/AuthProvider";
import { ApiError, apiFetch } from "../../lib/api";
import { ROLE_LABELS, SPORTS } from "../../lib/constants";
import { auth } from "../../lib/firebase";
import type { OrgType } from "../../types";

interface PendingInvitation {
  id: string;
  org_name: string;
  role: string;
  inviter_name?: string | null;
}

export function OnboardingPage() {
  const { me, refreshMe } = useAuth();
  const navigate = useNavigate();

  const [accountType, setAccountType] = useState<OrgType>("club");
  const [creating, setCreating] = useState(false);
  const [visibleInDirectory, setVisibleInDirectory] = useState(false);
  const [busyInvId, setBusyInvId] = useState<string | null>(null);
  const invitationsQuery = useQuery({
    queryKey: ["onboarding-invitations"],
    queryFn: () =>
      apiFetch<{ invitations: PendingInvitation[] }>("/v1/me/invitations").then(
        (r) => r.invitations
      ),
    retry: false,
  });
  const pendingInvitations = invitationsQuery.data ?? [];
  const [organizationName, setOrganizationName] = useState("");
  const [sports, setSports] = useState<string[]>([]);
  const [city, setCity] = useState("");
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [phone, setPhone] = useState("");
  // Consentements déjà donnés à l'inscription ; sinon (connexion Google directe) on les demande ici.
  const consentsGiven = localStorage.getItem("videolog_consents") === "1";
  const [ageConfirmed, setAgeConfirmed] = useState(consentsGiven);
  const [termsAccepted, setTermsAccepted] = useState(consentsGiven);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  if (me && !me.needs_onboarding) {
    return <Navigate to="/app" replace />;
  }

  const handleAcceptInvitation = async (invId: string) => {
    setError(null);
    if (!consentsGiven && (!ageConfirmed || !termsAccepted)) {
      setError("Confirmez votre âge et acceptez les conditions générales d'utilisation.");
      return;
    }
    setBusyInvId(invId);
    try {
      await apiFetch(`/v1/me/invitations/${invId}/accept`, {
        method: "POST",
        body: JSON.stringify({ age_confirmed: ageConfirmed, terms_accepted: termsAccepted }),
      });
      localStorage.removeItem("videolog_consents");
      await auth.currentUser?.getIdToken(true);
      await refreshMe();
      navigate("/app", { replace: true });
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Impossible d'accepter l'invitation.");
    } finally {
      setBusyInvId(null);
    }
  };

  const handleDeclineInvitation = async (invId: string) => {
    setBusyInvId(invId);
    try {
      await apiFetch(`/v1/me/invitations/${invId}/decline`, { method: "POST" });
      await invitationsQuery.refetch();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Impossible de refuser l'invitation.");
    } finally {
      setBusyInvId(null);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!ageConfirmed) {
      setError("L'accès est réservé aux personnes âgées de 15 ans et plus.");
      return;
    }
    if (!termsAccepted) {
      setError("Veuillez accepter les conditions générales d'utilisation.");
      return;
    }
    setLoading(true);
    const submitPayload = {
      account_type: accountType,
      organization_name: organizationName.trim(),
      sports,
      city: city.trim() || null,
      first_name: firstName.trim(),
      last_name: lastName.trim(),
      phone: phone.trim() || null,
      age_confirmed: ageConfirmed,
      terms_accepted: termsAccepted,
      visible_in_directory: visibleInDirectory,
    };
    const postOnboarding = () =>
      apiFetch("/v1/me/onboarding", {
        method: "POST",
        body: JSON.stringify(submitPayload),
      });

    try {
      try {
        await postOnboarding();
      } catch (err) {
        if (err instanceof ApiError && err.status === 403 && auth.currentUser) {
          // Force le renouvellement du JWT Firebase si l'e-mail vient d'être vérifié
          await auth.currentUser.reload();
          await auth.currentUser.getIdToken(true);
          await postOnboarding();
        } else {
          throw err;
        }
      }
      localStorage.removeItem("videolog_consents");
      await refreshMe();
      navigate("/app", { replace: true });
    } catch (err) {
      setError(
        err instanceof ApiError ? err.detail : "Impossible de finaliser la création."
      );
    } finally {
      setLoading(false);
    }
  };

  if (pendingInvitations.length > 0 && !creating) {
    return (
      <Container size={520} my={50}>
        <Title ta="center" fw={700}>
          Vous avez été invité
        </Title>
        <Text c="dimmed" size="sm" ta="center" mt={4}>
          Acceptez l'invitation pour rejoindre votre club ou votre coach.
        </Text>
        <Stack mt={24}>
          {error && (
            <Alert color="red" variant="light">
              {error}
            </Alert>
          )}
          {pendingInvitations.map((inv) => (
            <Paper key={inv.id} withBorder shadow="sm" p="lg" radius="md">
              <Stack gap="sm">
                <Text>
                  {inv.inviter_name ? <strong>{inv.inviter_name}</strong> : "Un coach"} vous invite à
                  rejoindre <strong>{inv.org_name}</strong> en tant que{" "}
                  <Badge size="sm">{ROLE_LABELS[inv.role] ?? inv.role}</Badge>
                </Text>
                {!consentsGiven && (
                  <>
                    <Checkbox
                      label="Je certifie avoir au moins 15 ans révolus"
                      checked={ageConfirmed}
                      onChange={(e) => setAgeConfirmed(e.currentTarget.checked)}
                    />
                    <Checkbox
                      label="J'accepte les conditions générales d'utilisation et la politique de confidentialité"
                      checked={termsAccepted}
                      onChange={(e) => setTermsAccepted(e.currentTarget.checked)}
                    />
                  </>
                )}
                <Group grow>
                  <Button
                    onClick={() => handleAcceptInvitation(inv.id)}
                    loading={busyInvId === inv.id}
                  >
                    Accepter
                  </Button>
                  <Button
                    variant="default"
                    onClick={() => handleDeclineInvitation(inv.id)}
                    disabled={busyInvId === inv.id}
                  >
                    Refuser
                  </Button>
                </Group>
              </Stack>
            </Paper>
          ))}
          <Button variant="subtle" color="gray" onClick={() => setCreating(true)}>
            Je représente un club ou je suis coach privé
          </Button>
        </Stack>
      </Container>
    );
  }

  return (
    <Container size={520} my={50}>
      <Title ta="center" fw={700}>
        Configurer votre organisation
      </Title>
      <Text c="dimmed" size="sm" ta="center" mt={4}>
        Dernière étape avant d'accéder à votre back-office
      </Text>

      <Paper withBorder shadow="sm" p={30} mt={24} radius="md">
        <form onSubmit={handleSubmit}>
          <Stack>
            {error && (
              <Alert color="red" variant="light">
                {error}
              </Alert>
            )}

            <SegmentedControl
              fullWidth
              value={accountType}
              onChange={(v) => setAccountType(v as OrgType)}
              data={[
                { label: "Club sportif", value: "club" },
                { label: "Coach privé", value: "solo_coach" },
              ]}
            />

            <TextInput
              label={
                accountType === "club" ? "Nom du club" : "Nom de votre activité / structure"
              }
              placeholder={
                accountType === "club" ? "Ex : Vélo Club Lyon" : "Ex : Coaching Marc Lenoir"
              }
              required
              value={organizationName}
              onChange={(e) => setOrganizationName(e.currentTarget.value)}
            />

            <MultiSelect
              label="Sports pratiqués"
              placeholder="Sélectionnez un ou plusieurs sports"
              data={SPORTS.map((s) => ({ value: s.value, label: s.label }))}
              value={sports}
              onChange={setSports}
            />

            <TextInput
              label="Ville"
              placeholder="Lyon"
              value={city}
              onChange={(e) => setCity(e.currentTarget.value)}
            />

            <Group grow>
              <TextInput
                label="Votre prénom"
                required
                value={firstName}
                onChange={(e) => setFirstName(e.currentTarget.value)}
              />
              <TextInput
                label="Votre nom"
                required
                value={lastName}
                onChange={(e) => setLastName(e.currentTarget.value)}
              />
            </Group>

            <TextInput
              label="Téléphone (optionnel)"
              value={phone}
              onChange={(e) => setPhone(e.currentTarget.value)}
            />

            <Switch
              label="Apparaître dans l'annuaire de l'application"
              description="Les sportifs pourront vous trouver et demander à vous rejoindre. Désactivé par défaut, modifiable à tout moment depuis votre profil."
              checked={visibleInDirectory}
              onChange={(e) => setVisibleInDirectory(e.currentTarget.checked)}
            />

            {!consentsGiven && (
              <>
                <Checkbox
                  label="Je certifie avoir au moins 15 ans révolus"
                  checked={ageConfirmed}
                  onChange={(e) => setAgeConfirmed(e.currentTarget.checked)}
                />
                <Checkbox
                  label="J'accepte les conditions générales d'utilisation et la politique de confidentialité"
                  checked={termsAccepted}
                  onChange={(e) => setTermsAccepted(e.currentTarget.checked)}
                />
              </>
            )}

            <Button type="submit" fullWidth loading={loading} mt="sm">
              Accéder au back-office
            </Button>
          </Stack>
        </form>
      </Paper>
    </Container>
  );
}
