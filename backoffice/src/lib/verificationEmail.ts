import { sendEmailVerification, type User } from "firebase/auth";
import { ApiError, apiFetch } from "./api";

/**
 * Envoie l'e-mail de confirmation d'adresse par notre serveur (SMTP videolog.app).
 * Si le serveur ne peut pas l'envoyer, repli sur l'e-mail de Firebase.
 * Une limite de fréquence (429) est remontée telle quelle : inutile de contourner par Firebase.
 */
export async function sendVerificationEmail(user: User): Promise<"smtp" | "firebase"> {
  try {
    await apiFetch("/v1/me/verification-email", { method: "POST" });
    return "smtp";
  } catch (err) {
    if (err instanceof ApiError && err.status === 429) throw err;
    await sendEmailVerification(user);
    return "firebase";
  }
}
