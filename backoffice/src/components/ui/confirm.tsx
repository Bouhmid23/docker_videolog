import { Text } from "@mantine/core";
import { modals } from "@mantine/modals";

type ConfirmOptions = {
  title: string;
  message: string;
  confirmLabel: string;
  onConfirm: () => void;
  danger?: boolean;
};

/** Modale de confirmation commune (suppression, retrait, révocation…). */
export function confirmAction({ title, message, confirmLabel, onConfirm, danger = true }: ConfirmOptions) {
  modals.openConfirmModal({
    title,
    centered: true,
    size: "sm",
    padding: "lg",
    children: <Text size="sm">{message}</Text>,
    labels: { confirm: confirmLabel, cancel: "Annuler" },
    confirmProps: { color: danger ? "red" : undefined },
    onConfirm,
  });
}
