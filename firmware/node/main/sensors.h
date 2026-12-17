#pragma once
/*
 * sensors : lecture des capteurs (DHT11, humidité du sol, PIR).
 * Reprend ce que ton programme de test a validé, rangé dans un module réutilisable.
 */
#include "esp_err.h"

typedef enum {
    SENSOR_OK = 0,
    SENSOR_TIMEOUT,        /* le capteur ne répond pas (câblage, alimentation) */
    SENSOR_OUT_OF_RANGE,   /* valeur hors des limites physiques du capteur */
    SENSOR_ERROR,          /* autre erreur (lecture corrompue...) */
} sensor_state_t;

typedef struct {
    float temperature_c;
    float humidity_pct;
    sensor_state_t dht_state;

    int soil_raw;          /* valeur brute de l'ADC, 0 à 4095 */
    sensor_state_t soil_state;

    int motion;            /* 1 si mouvement depuis la dernière lecture, sinon 0 */
} sensor_sample_t;

esp_err_t sensors_init(void);
void sensors_read(sensor_sample_t *out);

/* "ok", "timeout", "out_of_range" ou "error" : valeurs du contrat JSON. */
const char *sensor_state_str(sensor_state_t st);
