#pragma once
/*
 * time_sync : mise à l'heure de la carte par Internet (protocole SNTP).
 *
 * Pourquoi : l'ESP32 n'a pas de pile pour garder l'heure. Au démarrage il croit
 * être en 1970. Or chaque trame envoyée contient un horodatage ("ts") : sans
 * heure correcte, les mesures stockées n'auraient aucun sens.
 */
#include <stdint.h>
#include "esp_err.h"

/* Démarre SNTP (au premier appel) et attend la synchronisation.
 * Retourne ESP_OK si l'heure est à jour, ESP_ERR_TIMEOUT sinon. */
esp_err_t time_sync_wait(uint32_t timeout_ms);
