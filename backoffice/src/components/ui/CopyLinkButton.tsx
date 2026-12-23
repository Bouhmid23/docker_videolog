import { Button } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { Link2 } from "lucide-react";

/** Copie le lien public d'une session, quand le sportif l'a autorisé depuis son mobile. */
export function CopyLinkButton({ url }: { url: string }) {
  return (
    <Button
      size="xs"
      variant="light"
      leftSection={<Link2 size={14} />}
      onClick={() =>
        void navigator.clipboard
          .writeText(url)
          .then(() => notifications.show({ color: "teal", message: "Lien public copié." }))
          .catch(() => window.prompt("Copiez ce lien :", url))
      }
    >
      Copier le lien public
    </Button>
  );
}
