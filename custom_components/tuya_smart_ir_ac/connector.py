import logging

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.util.ssl import get_default_context
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .tuya_connector import TuyaOpenAPI, TuyaOpenPulsar, TuyaCloudPulsarTopic
from .bridge import TuyaPulsarBridge
from .api import TuyaClimateAPI, TuyaGenericAPI, TuyaSensorAPI
from .const import (
    TUYA_API_ENDPOINTS,
    TUYA_PULSAR_ENDPOINTS,
    CONF_ACCESS_ID,
    CONF_ACCESS_SECRET,
    CONF_TUYA_COUNTRY,
    CONF_ENABLE_PULSAR,
    DEFAULT_ENABLE_PULSAR
)

_LOGGER = logging.getLogger(__package__)

class TuyaConnector:
    """Manages Tuya Cloud connections, lifecycles, and API instances."""

    def __init__(self, hass: HomeAssistant, entry) -> None:
        """Initialize the connector."""
        self.hass = hass
        self.entry = entry
        
        self.api_client = None
        self.pulsar_client = None
        self.pulsar_bridge = None
        
        self.climate_api = None
        self.generic_api = None
        self.sensor_api = None

    async def async_setup_connections(self) -> None:
        """Set up and connect the API and Pulsar clients, and initialize APIs."""
        data = self.entry.data
        country = data.get(CONF_TUYA_COUNTRY, "")
        enable_pulsar = data.get(CONF_ENABLE_PULSAR, DEFAULT_ENABLE_PULSAR)
        session = async_get_clientsession(self.hass)

        _LOGGER.debug("[%s] Setting up Tuya Cloud connections and APIs...", self.entry.title)

        self.api_client = TuyaOpenAPI(
            endpoint=TUYA_API_ENDPOINTS.get(country, ""),
            access_id=data[CONF_ACCESS_ID],
            access_secret=data[CONF_ACCESS_SECRET],
            session=session
        )

        res = await self.api_client.connect()
        if res is None:
            _LOGGER.warning("[%s] Tuya Hub Connection Error: No response received from Tuya Cloud (possible network down). Retrying later...", self.entry.title)
            raise ConfigEntryNotReady("Tuya Hub Connection Error: No response received from Tuya Cloud during setup")
        
        if not res.get("success"):
            _LOGGER.error("[%s] Tuya Hub Login Error: %s", self.entry.title, res.get("msg"))
            await self.api_client.close()
            raise ConfigEntryAuthFailed(f"Tuya Hub Login Error: Authentication failed: {res.get('msg')}")

        if enable_pulsar:
            self.pulsar_client = TuyaOpenPulsar(
                ws_endpoint=TUYA_PULSAR_ENDPOINTS.get(country, ""),
                access_id=data[CONF_ACCESS_ID],
                access_secret=data[CONF_ACCESS_SECRET],
                topic=TuyaCloudPulsarTopic.PROD,
                session=session,
                ssl_context=get_default_context()
            )
            self.pulsar_bridge = TuyaPulsarBridge(self.hass, self.pulsar_client)
            await self.pulsar_client.start()

        self.climate_api = TuyaClimateAPI(self.hass, client=self.api_client, log_prefix=f"[{self.entry.title}]")
        self.generic_api = TuyaGenericAPI(self.hass, client=self.api_client, log_prefix=f"[{self.entry.title}]") 
        self.sensor_api = TuyaSensorAPI(self.hass, client=self.api_client, log_prefix=f"[{self.entry.title}]")

    async def async_close_connections(self) -> None:
        """Close all connections."""
        _LOGGER.debug("[%s] Closing Tuya Cloud connections.", self.entry.title)
        
        if self.api_client:
            try:
                await self.api_client.close()
            except Exception as e:
                _LOGGER.debug("[%s] Error closing API client: %s", self.entry.title, e)

        if self.pulsar_client:
            try:
                await self.pulsar_client.stop()
            except Exception as e:
                _LOGGER.debug("[%s] Error stopping Pulsar client: %s", self.entry.title, e)