import { useState } from "react";
import { Alert, Badge, Button, Container, Group, Paper, SimpleGrid, Stack, Table, Text, Title } from "@mantine/core";
import { useNavigate } from "react-router-dom";
import { apiFetch } from "../../../lib/api";
import type { SessionEndedSnapshot } from "../codecs/sessionSummary";
import { formatDurationHuman } from "../codecs/workoutUtils";
import { confirmAction } from "../../ui/confirm";

interface RoomEndedSummaryProps {
  summary: SessionEndedSnapshot;
  isCoach: boolean;
}

export function RoomEndedSummary({ summary, isCoach }: RoomEndedSummaryProps) {
  const navigate = useNavigate();
  const [finishing, setFinishing] = useState(false);
  const [finishedServer, setFinishedServer] = useState(false);
  const [finishError, setFinishError] = useState<string | null>(null);

  const [held, setHeld] = useState<"done" | "missed" | null>(null);
  const [holdBusy, setHoldBusy] = useState(false);
  const [holdError, setHoldError] = useState<string | null>(null);

  const decideHeld = async (status: "done" | "missed") => {
    if (!summary.orgId || !summary.plannedWorkoutId) return;
    setHoldBusy(true);
    setHoldError(null);
    try {
      await apiFetch(
        `/v1/orgs/${encodeURIComponent(summary.orgId)}/workouts/planned/${encodeURIComponent(summary.plannedWorkoutId)}`,
        { method: "PATCH", body: JSON.stringify({ status }) }
      );
      setHeld(status);
    } catch (err) {
      setHoldError(err instanceof Error ? err.message : "Impossible d'enregistrer ta réponse.");
    } finally {
      setHoldBusy(false);
    }
  };

  const workoutStatusText = summary.workout
    ? summary.workout.completed
      ? `Terminé (${summary.workout.totalSteps}/${summary.workout.totalSteps} étapes)`
      : summary.workout.started
        ? `Étape ${summary.workout.currentStepIdx + 1}/${summary.workout.totalSteps}`
        : "Non démarré"
    : "Session libre";

  const handleCloseServerSession = async () => {
    if (!summary.orgId || finishing || finishedServer) return;
    setFinishing(true);
    setFinishError(null);
    try {
      await apiFetch(
        `/v1/orgs/${encodeURIComponent(summary.orgId)}/sessions/${encodeURIComponent(
          summary.roomName
        )}/finish`,
        { method: "POST" }
      );
      setFinishedServer(true);
    } catch (err) {
      setFinishError(
        err instanceof Error ? err.message : "Impossible de clôturer la session."
      );
    } finally {
      setFinishing(false);
    }
  };

  return (
    <Container size={860} py="xl" id="roomEndedSummary">
      <Paper withBorder shadow="sm" radius="md" p="xl">
        <Stack gap="lg">
          <Stack gap={4} align="flex-start">
            <Badge color="teal" variant="light" size="lg">
              Séance terminée
            </Badge>
            <Title order={2}>{summary.title}</Title>
            <Text size="sm" c="dimmed">
              {[summary.orgName, summary.sport, summary.roomName].filter(Boolean).join(" · ")}
            </Text>
          </Stack>

          <SimpleGrid cols={{ base: 1, xs: 2, md: 4 }} spacing="sm">
            <Kpi label="Durée" value={formatDurationHuman(summary.durationS)} />
            <Kpi label="Participants" value={String(summary.participants.length)} />
            <Kpi label="Programme" value={workoutStatusText} small />
            <Kpi
              label="Enregistrement & repères"
              value={`${summary.hadRecording ? "Vidéo capturée" : "Sans vidéo"}${
                summary.markersCount > 0 ? ` · ${summary.markersCount} repère(s)` : ""
              }`}
              small
            />
          </SimpleGrid>

          {isCoach && summary.orgId && summary.plannedWorkoutId && (
            <Paper withBorder radius="md" p="md">
              <Stack gap="xs">
                <Text fw={600}>La séance prévue a-t-elle eu lieu ?</Text>
                {held ? (
                  <Text size="sm" c="dimmed">
                    {held === "done"
                      ? "C'est noté : la séance est marquée comme faite dans le calendrier."
                      : "C'est noté : la séance est marquée comme manquée dans le calendrier."}
                  </Text>
                ) : (
                  <Group gap="xs">
                    <Button color="teal" variant="light" loading={holdBusy} onClick={() => void decideHeld("done")}>
                      Oui, elle a eu lieu
                    </Button>
                    <Button color="red" variant="light" loading={holdBusy} onClick={() => void decideHeld("missed")}>
                      Non
                    </Button>
                  </Group>
                )}
                {holdError && (
                  <Text size="sm" c="red">
                    {holdError}
                  </Text>
                )}
              </Stack>
            </Paper>
          )}

          {summary.participants.length > 0 && (
            <Stack gap="xs">
              <Text fw={600}>Participants présents</Text>
              <Group gap="xs">
                {summary.participants.map((p) => (
                  <Badge key={p.identity} variant="light" color="cyan" size="lg" tt="none">
                    {p.name}
                    {p.role ? ` · ${p.role}` : ""}
                  </Badge>
                ))}
              </Group>
            </Stack>
          )}

          {summary.telemetryRows.length > 0 && (
            <Stack gap="xs">
              <Text fw={600}>Récapitulatif télémétrie</Text>
              <Table.ScrollContainer minWidth={520}>
                <Table striped withTableBorder>
                  <Table.Thead>
                    <Table.Tr>
                      <Table.Th>Athlète</Table.Th>
                      <Table.Th>FC moy / max</Table.Th>
                      <Table.Th>Vitesse max</Table.Th>
                      <Table.Th>Puissance moy</Table.Th>
                      <Table.Th>Paquets</Table.Th>
                    </Table.Tr>
                  </Table.Thead>
                  <Table.Tbody>
                    {summary.telemetryRows.map((row) => (
                      <Table.Tr key={row.identity}>
                        <Table.Td>{row.name}</Table.Td>
                        <Table.Td>{row.hrAvg !== null ? `${row.hrAvg} / ${row.hrMax} bpm` : "—"}</Table.Td>
                        <Table.Td>{row.speedMax !== null ? `${row.speedMax} km/h` : "—"}</Table.Td>
                        <Table.Td>{row.powerAvg !== null ? `${row.powerAvg} W` : "—"}</Table.Td>
                        <Table.Td>{row.samples}</Table.Td>
                      </Table.Tr>
                    ))}
                  </Table.Tbody>
                </Table>
              </Table.ScrollContainer>
            </Stack>
          )}

          {finishError && (
            <Alert color="red" variant="light">
              {finishError}
            </Alert>
          )}
          {finishedServer && (
            <Alert color="teal" variant="light">
              Session clôturée : plus personne ne peut la rejoindre, elle est convertie en activités.
            </Alert>
          )}

          <Group>
            <Button onClick={() => navigate("/app")}>Retour à l'accueil</Button>
            {summary.orgId && (
              <Button
                variant="default"
                onClick={() => navigate(`/app/sessions/${encodeURIComponent(summary.roomName)}`)}
              >
                Voir la fiche séance
              </Button>
            )}
            {isCoach && summary.orgId && !finishedServer && (
              <Button
                variant="light"
                color="red"
                loading={finishing}
                onClick={() =>
                  confirmAction({
                    title: "Clôturer la session",
                    message:
                      "La session est fermée pour tous : plus personne ne peut la rejoindre et elle est convertie en activités. Cette action est définitive.",
                    confirmLabel: "Clôturer la session",
                    onConfirm: () => void handleCloseServerSession(),
                  })
                }
              >
                Clôturer la session
              </Button>
            )}
          </Group>
        </Stack>
      </Paper>
    </Container>
  );
}

function Kpi({ label, value, small = false }: { label: string; value: string; small?: boolean }) {
  return (
    <Paper withBorder radius="md" p="md">
      <Text size="xs" c="dimmed" tt="uppercase" fw={600}>
        {label}
      </Text>
      <Text className="vl-kpi" fz={small ? 16 : 26} fw={700} mt={4}>
        {value}
      </Text>
    </Paper>
  );
}
