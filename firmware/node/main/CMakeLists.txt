# Declaration du composant "main" : la liste des fichiers C a compiler
# et des composants ESP-IDF dont ils ont besoin.

set(node_requires
    esp_wifi esp_netif esp_event nvs_flash   # reseau et stockage de la config Wi-Fi
    mqtt                                     # client MQTT (esp-mqtt)
    esp_adc esp_driver_gpio                  # capteur de sol (ADC) et broches (GPIO)
    esp_timer
)

# cJSON : integre a ESP-IDF jusqu'a la version 5.x. A partir de la 6.0 il est
# fourni par le registre de composants (voir idf_component.yml).
if(IDF_VERSION_MAJOR LESS 6)
    list(APPEND node_requires json)
endif()

idf_component_register(
    SRCS
        "main.c"
        "wifi_sta.c"
        "time_sync.c"
        "mqtt_link.c"
        "sensors.c"
        "rfid.c"
    INCLUDE_DIRS "."
    PRIV_REQUIRES ${node_requires}
)
