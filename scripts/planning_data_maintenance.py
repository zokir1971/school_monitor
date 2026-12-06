"""Manual queue recovery / scheduled run. Does not create or confirm deletion requests."""
import argparse
import asyncio
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

async def main():
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool
    from app.core.config import get_settings
    from app.modules.planning.services.data_maintenance_worker import tick
    settings=get_settings()
    engine=create_async_engine(settings.DATABASE_URL,poolclass=NullPool)
    try:
        await tick(engine,settings,budget=100)
        print('PLANNING_MAINTENANCE_TICK_OK')
    finally:await engine.dispose()

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--once',action='store_true',required=True)
    parser.parse_args()
    asyncio.run(main())
