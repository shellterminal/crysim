from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Asset, FeeSchedule, SlippageModel


def seed_reference_data(session: Session, settings: Settings) -> None:
    for symbol, name, precision in settings.seed_assets:
        existing = session.query(Asset).filter(Asset.symbol == symbol).one_or_none()
        if existing is None:
            session.add(Asset(symbol=symbol, name=name, precision=precision, is_seeded=True))

    default_fee = session.query(FeeSchedule).filter(FeeSchedule.market_id.is_(None), FeeSchedule.active.is_(True)).one_or_none()
    if default_fee is None:
        session.add(
            FeeSchedule(
                source_exchange="coinbase",
                market_id=None,
                maker_bps=max(settings.default_fee_bps // 2, 0),
                taker_bps=settings.default_fee_bps,
                source="seed_default",
                active=True,
            )
        )

    default_slippage = session.query(SlippageModel).filter(SlippageModel.market_id.is_(None), SlippageModel.active.is_(True)).one_or_none()
    if default_slippage is None:
        session.add(
            SlippageModel(
                market_id=None,
                source_exchange="coinbase",
                bps=settings.default_slippage_bps,
                active=True,
            )
        )

    session.flush()
