# -*- coding: utf-8 -*-
"""Fontes de leitura de velocidade da ambulância.

O sensor simulado lê a velocidade instantânea calculada pelo veículo no World.
Uma implementação Arduino poderá substituir esta classe mantendo o mesmo método.
"""


class SimulatedSpeedSensor:
    """Adapta a velocidade do veículo simulado para uma leitura de sensor em km/h."""

    source = "SENSOR_SIMULADO"
    simulated = True

    def read_kmh(self, vehicle):
        return round(max(0.0, vehicle.v * 3.6), 1)
