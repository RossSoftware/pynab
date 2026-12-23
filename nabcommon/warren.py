import asyncio
import json
import logging
import os

LOCAL_PORT = int(os.getenv("NABWARREND_LOCAL_PORT", "10545"))


async def release(writer):
    try:
        writer.close()
        await writer.wait_closed()
    except OSError:
        logging.warning("Warren lease connection closed unexpectedly")


async def request(packet, timeout):
    async def transaction():
        reader, writer = await asyncio.open_connection("127.0.0.1", LOCAL_PORT)
        try:
            writer.write((json.dumps(packet) + "\n").encode("utf-8"))
            await writer.drain()
            line = await reader.readline()
            response = json.loads(line.decode("utf-8"))
            if (
                not isinstance(response, dict)
                or response.get("status") != "ok"
            ):
                raise ValueError(f"Warren request failed: {response}")
            return response
        finally:
            writer.close()
            await writer.wait_closed()

    return await asyncio.wait_for(transaction(), timeout)


async def acquire(timeout):
    async def transaction():
        reader, writer = await asyncio.open_connection("127.0.0.1", LOCAL_PORT)
        try:
            writer.write(b'{"type":"acquire"}\n')
            await writer.drain()
            response = json.loads((await reader.readline()).decode("utf-8"))
            if (
                not isinstance(response, dict)
                or response.get("status") != "ok"
            ):
                raise ValueError(f"Warren acquire failed: {response}")
            return writer
        except BaseException:
            writer.close()
            await writer.wait_closed()
            raise

    return await asyncio.wait_for(transaction(), timeout)
