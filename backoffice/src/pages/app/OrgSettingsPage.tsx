import { useEffect, useState, type ReactNode } from "react";
import {
  Alert,
  Avatar,
  Badge,
  Button,
  Grid,
  Group,
  NumberInput,
  Paper,
  Stack,
  Switch,
  Text,
  Textarea,
  TextInput,
  ThemeIcon,
  Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation } from "@tanstack/react-query";
import { Building2, EyeOff, Search, Video, type LucideIcon } from "lucide-react";
import { useAuth } from "../../auth/AuthProvider";
import { ApiError, apiFetch } from "../../lib/api";
import { formatSportLabel, SPORTS } from "../../lib/constants";
import { MultiSelect } from "../../components/ui/MultiSelect";

/** Une carte : une icône, un titre, une phrase, puis les réglages. */
function Section({
  icon: Icon,
  color,
  title,
  help,
  children,
}: { icon: LucideIcon; color: string; title: string; help: string; children: ReactNode }) {
  return (
    <Paper withBorder radius="md" p="md">
      <Group gap="sm" wrap="nowrap" mb="md">
        <ThemeIcon variant="light" color={color} radius="md" size={36}>
          <Icon size={19} />
        </ThemeIcon>
        <div>
          <Title order={4}>{title}</Title>
          <Text size="sm" c="dimmed">
            {help}
          </Text>
        </div>
      </Group>
      <Stack>{children}</Stack>
    </Paper>
  );
}

export function OrgSettingsPage() {
  const { activeMembership, refreshMe } = useAuth();
  const org = activeMembership?.organization;

  const [name, setName] = useState(org?.name ?? "");
  const [sports, setSports] = useState<string[]>(org?.sports ?? []);
  const [city, setCity] = useState(org?.city ?? "");
  const [description, setDescription] = useState(org?.description ?? "");
  const [isPublic, setIsPublic] = useState<boolean>(org?.is_public !== false);
  const [acceptingJoinRequests, setAcceptingJoinRequests] = useState<boolean>(
    org?.accepting_join_requests !== false
  );
  const [maxRecordingMin, setMaxRecordingMin] = useState<number>(
    Math.max(1, Math.round((org?.settings?.max_recording_s ?? 180) / 60))
  );

  useEffect(() => {
    if (org) {
      setName(org.name ?? "");
      setSports(org.sports ?? []);
      setCity(org.city ?? "");
      setDescription(org.description ?? "");
      setIsPublic(org.is_public !== false);
      setAcceptingJoinRequests(org.accepting_join_requests !== false);
      setMaxRecordingMin(
        Math.max(1, Math.round((org.settings?.max_recording_s ?? 180) / 60))
      );
    }
  }, [org]);

  const mutation = useMutation({
    mutationFn: () =>
      apiFetch(`/v1/orgs/${org?.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          name: name.trim(),
          sports,
          city: city.trim() || null,
          description: description.trim() || null,
          is_public: isPublic,
          accepting_join_requests: acceptingJoinRequests,
          settings: {
            max_recording_s: Math.min(28800, Math.max(60, Math.round(maxRecordingMin * 60))),
          },
        }),
      }),
    onSuccess: async () => {
      await refreshMe();
      notifications.show({ color: "green", message: "Organisation mise à jour." });
    },
    onError: (err) => {
      notifications.show({
        color: "red",
        message: err instanceof ApiError ? err.detail : "Erreur lors de la sauvegarde.",
      });
    },
  });

  // Ce qui diffère de ce qui est enregistré : sans cela, rien à enregistrer.
  const dirty =
    org != null &&
    (name !== (org.name ?? "") ||
      sports.join() !== (org.sports ?? []).join() ||
      city !== (org.city ?? "") ||
      description !== (org.description ?? "") ||
      isPublic !== (org.is_public !== false) ||
      acceptingJoinRequests !== (org.accepting_join_requests !== false) ||
      maxRecordingMin !== Math.max(1, Math.round((org.settings?.max_recording_s ?? 180) / 60)));

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        mutation.mutate();
      }}
    >
      <Stack gap="md">
        <Title order={2}>Mon organisation</Title>

        <Grid gutter="md">
          <Grid.Col span={{ base: 12, lg: 8 }}>
            <Stack gap="md">
              <Section icon={Building2} color="blue" title="Mon club" help="Les informations de base.">
                <TextInput label="Nom" required value={name} onChange={(e) => setName(e.currentTarget.value)} />
                <TextInput label="Ville" value={city} onChange={(e) => setCity(e.currentTarget.value)} />
                <MultiSelect
                  label="Sports pratiqués"
                  data={SPORTS.map((x) => ({ value: x.value, label: x.label }))}
                  value={sports}
                  onChange={setSports}
                />
              </Section>

              <Section
                icon={Search}
                color="teal"
                title="Être trouvé par les sportifs"
                help="Ce qui se passe dans l'application mobile quand un sportif cherche un club."
              >
                <Switch
                  label="Les sportifs peuvent trouver mon club dans l'application"
                  checked={isPublic}
                  onChange={(e) => setIsPublic(e.currentTarget.checked)}
                />
                <Switch
                  label="Ils peuvent demander à le rejoindre"
                  description={
                    isPublic
                      ? "Les demandes arrivent dans « Invitations & Demandes »."
                      : "Impossible tant que le club est masqué."
                  }
                  checked={isPublic && acceptingJoinRequests}
                  disabled={!isPublic}
                  onChange={(e) => setAcceptingJoinRequests(e.currentTarget.checked)}
                />
                <Textarea
                  label="Présentation du club"
                  placeholder="Ex : club de cyclisme et course à pied, tous niveaux, deux séances encadrées par semaine."
                  autosize
                  minRows={3}
                  maxLength={1000}
                  value={description}
                  onChange={(e) => setDescription(e.currentTarget.value)}
                />
              </Section>

              <Section
                icon={Video}
                color="grape"
                title="Vidéo"
                help="Pendant une session en direct, l'enregistrement vidéo s'arrête tout seul après cette durée."
              >
                <Group gap="xs" align="flex-end">
                  <NumberInput
                    label="Durée maximale (minutes)"
                    min={1}
                    max={480}
                    w={200}
                    value={maxRecordingMin}
                    onChange={(v) => setMaxRecordingMin(Math.max(1, Math.min(480, Number(v || 3))))}
                  />
                  {[3, 15, 60, 120].map((n) => (
                    <Button
                      key={n}
                      type="button"
                      variant={maxRecordingMin === n ? "filled" : "default"}
                      onClick={() => setMaxRecordingMin(n)}
                    >
                      {n} min
                    </Button>
                  ))}
                </Group>
              </Section>
            </Stack>
          </Grid.Col>

          <Grid.Col span={{ base: 12, lg: 4 }}>
            <Stack gap="xs" style={{ position: "sticky", top: 80 }}>
              <Text fw={700}>Ce que voient les sportifs</Text>
              {isPublic ? (
                <Paper withBorder radius="lg" p="md">
                  <Group wrap="nowrap" gap="sm" mb="sm">
                    <Avatar radius="xl" color="blue" size={44}>
                      {name.trim().slice(0, 2).toUpperCase()}
                    </Avatar>
                    <div>
                      <Text fw={700}>{name.trim() || "Nom du club"}</Text>
                      <Text size="xs" c="dimmed">
                        {city.trim() || "Ville non indiquée"}
                      </Text>
                    </div>
                  </Group>
                  <Group gap={4} mb="sm">
                    {sports.map((v) => (
                      <Badge key={v} variant="light">
                        {formatSportLabel(v)}
                      </Badge>
                    ))}
                  </Group>
                  <Text size="sm" c={description.trim() ? undefined : "dimmed"} mb="sm">
                    {description.trim() || "Aucune présentation. Quelques phrases aident à vous choisir."}
                  </Text>
                  {acceptingJoinRequests && (
                    <Button fullWidth size="xs" component="div">
                      Demander à rejoindre
                    </Button>
                  )}
                </Paper>
              ) : (
                <Alert color="gray" icon={<EyeOff size={18} />} title="Club masqué">
                  Les sportifs ne le voient pas. Vous pouvez toujours les inviter.
                </Alert>
              )}
              <Text size="xs" c="dimmed">
                Aperçu indicatif : l&apos;écran de l&apos;application peut être différent.
              </Text>
            </Stack>
          </Grid.Col>
        </Grid>

        <Paper
          withBorder
          radius="md"
          p="sm"
          style={{ position: "sticky", bottom: 8, zIndex: 10, background: "var(--mantine-color-body)" }}
        >
          <Group justify="space-between">
            <Text size="sm" c={dirty ? "yellow" : "dimmed"}>
              {dirty ? "Modifications non enregistrées" : "Tout est enregistré"}
            </Text>
            <Button type="submit" loading={mutation.isPending} disabled={!dirty}>
              Enregistrer
            </Button>
          </Group>
        </Paper>
      </Stack>
    </form>
  );
}
