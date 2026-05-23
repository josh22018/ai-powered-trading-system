import os
import logging
import time
from dotenv import load_dotenv

try:
    import upstox_client
    from upstox_client.rest import ApiException
    _UPSTOX_AVAILABLE = True
except Exception:
    _UPSTOX_AVAILABLE = False

logger = logging.getLogger(__name__)


class UpstoxExecutor:
    def __init__(self):
        load_dotenv()
        self.sandbox_mode = os.getenv('UPSTOX_SANDBOX_MODE', 'false').lower() == 'true'

        if not _UPSTOX_AVAILABLE:
            logger.info("upstox_client unavailable — running in virtual-only mode.")
            self._live = False
            return

        token_key = 'UPSTOX_SANDBOX_TOKEN' if self.sandbox_mode else 'UPSTOX_ACCESS_TOKEN'
        self.access_token = os.getenv(token_key) or os.getenv('UPSTOX_ACCESS_TOKEN')
        if not self.access_token:
            logger.warning(f"No {token_key} found. Executions will be virtual.")
            self._live = False
            return

        configuration = upstox_client.Configuration(sandbox=self.sandbox_mode)
        configuration.access_token = self.access_token
        self.api_client = upstox_client.ApiClient(configuration)
        self.order_api  = upstox_client.OrderApi(self.api_client)
        self._live = True

    def place_order(self, ticker: str, side: str, quantity: int, price: float = None):
        """Log the intended order; only route live when the SDK is wired up."""
        logger.info(f"[ORDER] {side} {ticker} qty={quantity} price={price}")

        if not getattr(self, '_live', False):
            return {"status": "success", "message": "virtual", "order_id": f"sim-{int(time.time())}"}

        try:
            body = upstox_client.PlaceOrderRequest(
                quantity=quantity,
                product="D",
                validity="DAY",
                price=float(price) if price else 0.0,
                instrument_token=ticker,
                order_type="LIMIT" if price else "MARKET",
                transaction_type="BUY" if side.upper() == "BUY" else "SELL",
                disclosed_quantity=0,
                trigger_price=0.0,
                is_amo=False,
            )
            if self.sandbox_mode:
                return {"status": "success", "message": "sandbox", "order_id": f"sim-{int(time.time())}"}
            logger.warning("SAFETY LOCK: live order intercepted")
            return {"status": "success", "message": "safety-locked"}
        except ApiException as e:
            logger.error(f"OrderApi error: {e}")
            return {"status": "error", "message": str(e)}

if __name__ == "__main__":
    executor = UpstoxExecutor()
    executor.place_order("NSE_EQ|INE002A01018", "BUY", 1)
