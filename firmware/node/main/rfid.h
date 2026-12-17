#pragma once
/*
 * rfid : lecteur de badges RC522.
 *
 * Ce module est volontairement séparé du reste : le lecteur n'est pas encore
 * soudé, et le code d'accès au RC522 dépend de la version de la bibliothèque
 * que tu as testée. L'interface ci-dessous ne change pas, seule l'intérieur de
 * rfid.c sera complété avec ton code qui fonctionne.
 */
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"

/* Fonction appelée à chaque badge lu, avec l'UID sous forme "A4:7B:19:02". */
typedef void (*rfid_uid_cb_t)(const char *uid);

esp_err_t rfid_init(rfid_uid_cb_t cb);

/* NULL si le RFID est désactivé (la clé "rfid" est alors absente de sensor_status),
 * sinon "ok" ou "error". */
const char *rfid_status(void);

/* Aides pour ton code RC522 : */

/* Convertit les octets de l'UID en texte "A4:7B:19:02". */
void rfid_uid_to_string(const uint8_t *uid, size_t len, char *out, size_t out_len);

/* À appeler quand un badge est lu : applique l'anti-rebond (même badge ignoré
 * pendant 3 s) puis appelle le callback. */
void rfid_notify_uid(const char *uid);
