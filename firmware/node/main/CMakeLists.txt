# Declaration du composant "main" : la liste des fichiers C a compiler
# et des composants ESP-IDF dont ils ont besoin.
idf_component_register(
    SRCS
        "main.c"
        "wifi_sta.c"
        "time_sync.c"
        "mqtt_link.c"
        "sensors.c"
        "rfid.c"
    INCLUDE_DIRS "."
    PRIV_REQUIRES
        esp_wifi esp_netif esp_event nvs_flash   # reseau et stockage de la config Wi-Fi
        mqtt                                     # client MQTT (esp-mqtt)
        json                                     # cJSON
        esp_adc driver                           # capteur de sol (ADC) et broches (GPIO)
        esp_timer
)
