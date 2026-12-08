import { useState } from "react";
import { Alert, Anchor, Button, Container, Group, Image, Paper, PasswordInput, Stack, Text, Title } from "@mantine/core";
import { applyActionCode, confirmPasswordReset } from "firebase/auth";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../../auth/AuthProvider";
import { PasswordRules } from "../../components/ui/PasswordRules";
import { auth } from "../../lib/firebase";
import { isStrongPassword } from "../../lib/password";

type Status = "idle" | "loading" | "done" | "invalid" | "error";

export function AuthActionPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const { firebaseUser, refreshMe } = useAuth();
  const [status, setStatus] = useState<Status>("idle");

  const mode = params.get("mode");
  const oobCode = params.get("oobCode");
  const reset = mode === "resetPassword";
  const supported = (mode === "verifyEmail" || reset) && !!oobCode;
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const mismatch = confirmation !== "" && confirmation !== password;

  const handleConfirm = async () => {
    if (!oobCode) return;
    setStatus("loading");
    try {
      if (reset) await confirmPasswordReset(auth, oobCode, password);
      else await applyActionCode(auth, oobCode);
      setStatus("done");
    } catch (err: unknown) {
      const code = (err as { code?: string })?.code;
      setStatus(
        code === "auth/invalid-action-code" || code === "auth/expired-action-code" ? "invalid" : "error",
      );
    }
  };

  const handleContinue = async () => {
    if (!firebaseUser) {
      navigate("/login", { replace: true });
      return;
    }
    await firebaseUser.reload();
    await firebaseUser.getIdToken(true);
    await refreshMe();
    navigate("/onboarding", { replace: true });
  };

  return (
    <Container size={440} my={60}>
      <Group justify="center" gap="sm" mb={4}>
        <Image src="/logo.png" alt="VideoLog" h={38} w="auto" />
        <Title className="vl-display" order={1} fz={32} c="#eef2f6">
          VIDEOLOG
        </Title>
      </Group>

      <Paper withBorder shadow="sm" p={30} mt={24} radius="md">
        <Stack>
          {!supported && (
            <>
              <Alert color="orange" variant="light">
                Ce lien n'est pas valide.
              </Alert>
              <Anchor component={Link} to="/login" size="sm" ta="center">
                Retour à la connexion
              </Anchor>
            </>
          )}

          {supported && reset && (status === "idle" || status === "loading" || status === "error") && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (isStrongPassword(password) && confirmation === password) handleConfirm();
              }}
            >
              <Stack>
                <Title order={3} ta="center">
                  Choisissez un nouveau mot de passe
                </Title>
                {status === "error" && (
                  <Alert color="red" variant="light">
                    Le changement a échoué. Réessayez dans un instant.
                  </Alert>
                )}
                <PasswordInput
                  label="Nouveau mot de passe"
                  required
                  autoComplete="new-password"
                  value={password}
                  onChange={(e) => setPassword(e.currentTarget.value)}
                />
                <PasswordRules password={password} />
                <PasswordInput
                  label="Confirmer le mot de passe"
                  required
                  autoComplete="new-password"
                  value={confirmation}
                  error={mismatch ? "Les deux mots de passe sont différents." : undefined}
                  onChange={(e) => setConfirmation(e.currentTarget.value)}
                />
                <Button type="submit" fullWidth loading={status === "loading"} disabled={!isStrongPassword(password) || confirmation !== password}>
                  Enregistrer
                </Button>
              </Stack>
            </form>
          )}

          {supported && !reset && (status === "idle" || status === "loading" || status === "error") && (
            <>
              <Title order={3} ta="center">
                Confirmez votre adresse e-mail
              </Title>
              <Text size="sm" ta="center" c="dimmed">
                Une dernière étape pour activer votre compte Videolog.
              </Text>
              {status === "error" && (
                <Alert color="red" variant="light">
                  La confirmation a échoué. Réessayez dans un instant.
                </Alert>
              )}
              <Button fullWidth onClick={handleConfirm} loading={status === "loading"}>
                Confirmer mon adresse
              </Button>
            </>
          )}

          {supported && !reset && status === "done" && (
            <>
              <Alert color="green" variant="light">
                Adresse confirmée. Votre compte est activé.
              </Alert>
              <Button fullWidth onClick={handleContinue}>
                Continuer
              </Button>
            </>
          )}

          {supported && reset && status === "done" && (
            <>
              <Alert color="green" variant="light">
                Mot de passe changé. Vous pouvez vous connecter, ici ou dans l'application.
              </Alert>
              <Button fullWidth component={Link} to="/login">
                Se connecter
              </Button>
            </>
          )}

          {supported && reset && status === "invalid" && (
            <>
              <Alert color="orange" variant="light">
                Ce lien a expiré ou a déjà été utilisé.
              </Alert>
              <Button fullWidth component={Link} to="/forgot-password">
                Demander un nouveau lien
              </Button>
            </>
          )}

          {supported && !reset && status === "invalid" && (
            <>
              <Alert color="orange" variant="light">
                Ce lien a expiré ou a déjà été utilisé. Connectez-vous pour recevoir un nouveau lien de
                confirmation.
              </Alert>
              <Button fullWidth component={Link} to="/login">
                Se connecter
              </Button>
            </>
          )}
        </Stack>
      </Paper>
    </Container>
  );
}
