#pragma once
/*
 * wifi_sta : connexion de la carte au réseau Wi-Fi de la maison / de l'entreprise.
 *
 * "STA" veut dire "station" : la carte se comporte comme un client Wi-Fi
 * (comme ton téléphone), par opposition au mode "AP" où elle créerait son
 * propre réseau.
 */
#include <stdint.h>
#include "esp_err.h"

/* Initialise le Wi-Fi et lance la connexion (ne bloque pas). */
esp_err_t wifi_sta_start(void);

/* Bloque jusqu'à ce que la carte ait obtenu une adresse IP. */
void wifi_sta_wait_connected(void);

/* Force du signal en dBm (-100 = aucun signal / non connecté). */
int wifi_sta_rssi(void);

/* Nombre de déconnexions Wi-Fi depuis le démarrage. */
uint32_t wifi_sta_reconnect_count(void);
