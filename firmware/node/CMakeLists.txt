# Fichier de construction à la racine du projet ESP-IDF.
# Il dit à CMake : "ce dossier est un projet ESP-IDF qui s'appelle node".
cmake_minimum_required(VERSION 3.16)

include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(node)
