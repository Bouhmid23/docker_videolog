import { useEffect, useState } from "react";
import {
  Alert,
  Badge,
  Button,
  Center,
  Checkbox,
  Container,
  Divider,
  Group,
  Loader,
  Paper,
  PasswordInput,
  Stack,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import {
  createUserWithEmailAndPassword,
  signInWithEmailAndPassword,
  signInWithPopup,
} from "firebase/auth";
import { useNavigate, useParams } from "react-router-dom";
import { useAuth } from "../../auth/AuthProvider";
import { ApiError, apiFetch } from "../../lib/api";
import { ANDROID_APP_URL, ROLE_LABELS } from "../../lib/constants";
import { PasswordRules } from "../../components/ui/PasswordRules";
import { auth, googleProvider } from "../../lib/firebase";
import { isStrongPassword, WEAK_PASSWORD } from "../../lib/password";

interface InvitationPreview {
  org_name: string;
  org_type: string;
  role: string;
  masked_email: string;
  email: string;
  account_exists: boolean;
  expires_at: string;
}

export function InvitePage() {
  const { token } = useParams<{ token: string }>();
  const navigate = useNavigate();
  const { firebaseUser, refreshMe, logout } = useAuth();

  const [preview, setPreview] = useState<InvitationPreview | null>(null);
  const [loadingPreview, setLoadingPreview] = useState(true);
  const [previewError, setPreviewError] = useState<string | null>(null);

  const [mode, setMode] = useState<"register" | "login">("register");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [ageConfirmed, setAgeConfirmed] = useState(false);
  const [termsAccepted, setTermsAccepted] = useState(false);
  const [needConsent, setNeedConsent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [joined, setJoined] = useState(false);

  // Un compte existant a déjà donné son âge et accepté les CGU : on ne les redemande qu'aux nouveaux.
  const showConsents = needConsent || (!firebaseUser && !(preview?.account_exists ?? false));

  useEffect(() => {
    if (!token) return;
    setLoadingPreview(true);
    apiFetch<InvitationPreview>(`/v1/invitations/${token}`, { skipAuth: true })
      .then((data) => {
        setPreview(data);
        setEmail(data.email);
        setMode(data.account_exists ? "login" : "register");
        setPreviewError(null);
      })
      .catch((err) => {
        setPreviewError(
          err instanceof ApiError ? err.detail : "Invitation invalide ou expirée."
        );
      })
      .finally(() => setLoadingPreview(false));
  }, [token]);

  const acceptInvitation = async () => {
    if (!token) return;
    await apiFetch(`/v1/invitations/${token}/accept`, {
      method: "POST",
      body: JSON.stringify({
        first_name: firstName.trim() || undefined,
        last_name: lastName.trim() || undefined,
        age_confirmed: ageConfirmed,
        terms_accepted: termsAccepted,
      }),
    });
    await auth.currentUser?.getIdToken(true);
    await refreshMe();
    // Un sportif suit ses séances dans l'application mobile : on lui explique la suite.
    if (preview?.role === "athlete") {
      setJoined(true);
    } else {
      navigate("/app", { replace: true });
    }
  };

  const handleAcceptLoggedIn = async () => {
    if (showConsents && !ageConfirmed) {
      setError("L'accès est réservé aux personnes âgées de 15 ans et plus.");
      return;
    }
    if (showConsents && !termsAccepted) {
      setError("Veuillez accepter les conditions générales d'utilisation.");
      return;
    }
    setError(null);
    setSubmitting(true);
    try {
      await acceptInvitation();
    } catch (err) {
      if (err instanceof ApiError && err.status === 422) setNeedConsent(true);
      setError(err instanceof ApiError ? err.detail : "Impossible d'accepter l'invitation.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleAuthSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (showConsents && !ageConfirmed) {
      setError("L'accès est réservé aux personnes âgées de 15 ans et plus.");
      return;
    }
    if (showConsents && !termsAccepted) {
      setError("Veuillez accepter les conditions générales d'utilisation.");
      return;
    }
    if (mode === "register" && !isStrongPassword(password)) {
      setError(WEAK_PASSWORD);
      return;
    }

    setSubmitting(true);
    try {
      if (mode === "register") {
        await createUserWithEmailAndPassword(auth, email.trim(), password);
      } else {
        await signInWithEmailAndPassword(auth, email.trim(), password);
      }
      await acceptInvitation();
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        setError(err.detail);
      } else {
        const code = (err as { code?: string })?.code;
        if (code === "auth/email-already-in-use") {
          setError("Un compte existe déjà avec cet e-mail. Passez en mode Connexion.");
          setMode("login");
        } else {
          setError("Échec de l'authentification ou de l'acceptation.");
        }
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleGoogle = async () => {
    if (showConsents && !ageConfirmed) {
      setError("L'accès est réservé aux personnes âgées de 15 ans et plus.");
      return;
    }
    if (showConsents && !termsAccepted) {
      setError("Veuillez accepter les conditions générales d'utilisation.");
      return;
    }
    setError(null);
    setSubmitting(true);
    try {
      await signInWithPopup(auth, googleProvider);
      await acceptInvitation();
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.detail
          : "La connexion Google ou l'acceptation a échoué."
      );
    } finally {
      setSubmitting(false);
    }
  };

  if (loadingPreview) {
    return (
      <Center h="100vh">
        <Loader />
      </Center>
    );
  }

  if (previewError || !preview) {
    return (
      <Container size={460} my={60}>
        <Paper withBorder p={30} radius="md">
          <Alert color="red" title="Invitation indisponible">
            {previewError ?? "Ce lien n'est plus valide."}
          </Alert>
        </Paper>
      </Container>
    );
  }

  if (joined) {
    return (
      <Container size={480} my={50}>
        <Paper withBorder shadow="sm" p={30} radius="md">
          <Stack>
            <Title order={3} ta="center">
              Vous faites partie de {preview.org_name}
            </Title>
            <Text size="sm" ta="center">
              Vos séances se suivent dans l'application Videolog. Installez-la sur votre
              téléphone Android, puis connectez-vous avec <strong>{preview.email}</strong>.
            </Text>
            {ANDROID_APP_URL ? (
              <Button component="a" href={ANDROID_APP_URL} fullWidth>
                Télécharger l'application Android
              </Button>
            ) : (
              <Alert color="blue" variant="light">
                Demandez le lien de l'application à votre coach.
              </Alert>
            )}
            <Button variant="subtle" color="gray" onClick={() => navigate("/app", { replace: true })}>
              Continuer sur le portail
            </Button>
          </Stack>
        </Paper>
      </Container>
    );
  }

  const wrongAccount =
    Boolean(firebaseUser?.email) &&
    firebaseUser!.email!.toLowerCase() !== preview.email.toLowerCase();

  return (
    <Container size={480} my={50}>
      <Title ta="center" fw={700}>
        Invitation Videolog
      </Title>
      <Text c="dimmed" size="sm" ta="center" mt={4}>
        Rejoindre <strong>{preview.org_name}</strong> en tant que{" "}
        <Badge size="sm">{ROLE_LABELS[preview.role] ?? preview.role}</Badge>
      </Text>

      <Paper withBorder shadow="sm" p={30} mt={24} radius="md">
        <Stack>
          <Text size="xs" c="dimmed">
            Adresse invitée : <strong>{preview.email}</strong>
          </Text>

          {error && (
            <Alert color="red" variant="light">
              {error}
            </Alert>
          )}

          {showConsents && (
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

          {firebaseUser ? (
            <Stack>
              {wrongAccount ? (
                <Alert color="orange" variant="light">
                  Cette invitation est destinée à <strong>{preview.email}</strong>, mais vous êtes
                  connecté avec <strong>{firebaseUser.email}</strong>. Changez de compte pour
                  continuer.
                </Alert>
              ) : (
                <>
                  <Alert color="blue" variant="light">
                    Connecté en tant que <strong>{firebaseUser.email}</strong>.
                  </Alert>
                  <Button onClick={handleAcceptLoggedIn} loading={submitting}>
                    Accepter l'invitation
                  </Button>
                </>
              )}
              <Button variant="subtle" color="gray" onClick={logout}>
                Changer de compte
              </Button>
            </Stack>
          ) : (
            <>
              <Button variant="default" fullWidth onClick={handleGoogle} loading={submitting}>
                Continuer avec Google
              </Button>

              <Divider label="ou par e-mail" labelPosition="center" />

              <Group grow>
                <Button
                  variant={mode === "register" ? "filled" : "light"}
                  size="xs"
                  onClick={() => setMode("register")}
                >
                  Créer mon compte
                </Button>
                <Button
                  variant={mode === "login" ? "filled" : "light"}
                  size="xs"
                  onClick={() => setMode("login")}
                >
                  J'ai déjà un compte
                </Button>
              </Group>

              <form onSubmit={handleAuthSubmit}>
                <Stack>
                  {mode === "register" && (
                    <Group grow>
                      <TextInput
                        label="Prénom"
                        required
                        value={firstName}
                        onChange={(e) => setFirstName(e.currentTarget.value)}
                      />
                      <TextInput
                        label="Nom"
                        required
                        value={lastName}
                        onChange={(e) => setLastName(e.currentTarget.value)}
                      />
                    </Group>
                  )}
                  <TextInput
                    label="Adresse e-mail invitée"
                    type="email"
                    required
                    readOnly
                    value={email}
                    description="Cette invitation est liée à cette adresse."
                  />
                  <PasswordInput
                    label="Mot de passe"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.currentTarget.value)}
                  />
                  {mode === "register" && <PasswordRules password={password} />}
                  <Button type="submit" fullWidth loading={submitting}>
                    {mode === "register" ? "Créer mon compte et rejoindre" : "Me connecter et rejoindre"}
                  </Button>
                </Stack>
              </form>
            </>
          )}
        </Stack>
      </Paper>
    </Container>
  );
}
