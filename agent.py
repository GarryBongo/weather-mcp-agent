import json
import os
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parent
MODEL = "openai/gpt-6.2-sol"
URL = "https://weather.chukai.io/mcp"
GEO, WEATHER = "geocode_location", "get_weather_forecast"
PROMPT = """Ты погодный агент. Для каждого вопроса о текущей погоде, даже уточнения,
сначала вызови geocode_location с названием города в именительном падеже на русском,
затем get_weather_forecast по полученным координатам. Один город за раз.
Учитывай контекст. Если город непонятен, спроси его. Поддерживается только текущая погода.
После получения current_weather ответь кратко по-русски, укажи город, температуру °C,
условия по коду WMO, скорость ветра м/с и местное время данных. Не выдумывай данные."""

def key():
    value = os.getenv("VSELLM_API_KEY")
    if not value and (ROOT / ".env").exists():
        value = (ROOT / ".env").read_text(encoding="utf-8-sig").strip().removeprefix("VSELLM_API_KEY=")
    if not value:
        raise ValueError("Укажите ключ VseLLM в .env.")
    return value

class MCP:
    def __init__(self):
        self.http = requests.Session()
        self.http.headers["Accept"] = "application/json, text/event-stream"
        self.seq = 0

    def rpc(self, method, params):
        self.seq += 1
        data = dict(jsonrpc="2.0", method=method, params=params)
        if not method.startswith("notifications/"):
            data["id"] = self.seq
        r = self.http.post(URL, json=data, timeout=18)
        r.raise_for_status()
        if "id" not in data:
            return
        if "Mcp-Session-Id" in r.headers:
            self.http.headers["Mcp-Session-Id"] = r.headers["Mcp-Session-Id"]
        body = r.content.decode()
        msg = json.loads(next((s[5:] for s in body.splitlines() if s.startswith("data:")), body))
        return msg["result"]

    def tools(self):
        init = self.rpc("initialize", dict(protocolVersion="2025-03-26", capabilities={},
                       clientInfo=dict(name="WeatherChat", version="1.0")))
        self.http.headers["MCP-Protocol-Version"] = init["protocolVersion"]
        self.rpc("notifications/initialized", {})
        result = []
        for t in self.rpc("tools/list", {})["tools"]:
            if t["name"] in (GEO, WEATHER):
                schema = t["inputSchema"]
                schema["properties"] = {k:v for k,v in schema["properties"].items()
                                        if k in ("name","latitude","longitude")}
                result.append(dict(type="function", function=dict(name=t["name"],
                    description=t["description"].split("Args:")[0], parameters=schema)))
        if len(result) != 2:
            raise RuntimeError()
        return result

    def call(self, name, args):
        result = self.rpc("tools/call", dict(name=name, arguments=args))
        if result.get("isError"):
            raise RuntimeError()
        return json.loads(result["content"][0]["text"])

def complete(messages, tools):
    payload = dict(model=MODEL, messages=messages)
    if tools:
        payload.update(tools=tools, tool_choice="auto")
    r = requests.post("https://api.vsellm.ru/v1/chat/completions",
        headers={"Authorization":"Bearer " + key()}, json=payload, timeout=65,
        allow_redirects=False)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]

def ask(history):
    log = []
    mcp = MCP()
    stage = "MCP"
    try:
        tools = mcp.tools()
        messages = [dict(role="system", content=PROMPT)] + history[-9:]
        place = weather = None
        for _ in range(5):
            stage = "VseLLM"
            msg = complete(messages, tools if not weather else [])
            calls = msg.get("tool_calls")
            if not calls:
                if weather and msg.get("content"):
                    return dict(answer=msg["content"], log=log, data=weather)
                return dict(answer="Уточните город для запроса текущей погоды.", log=log)
            messages.append(dict(role="assistant", content=msg.get("content"), tool_calls=calls))
            for call in calls:
                fn = call["function"]
                name = fn["name"]
                args = json.loads(fn["arguments"])
                if name == GEO:
                    city = args["name"].strip()[:100]
                    params = dict(name=city, language="ru", count=1)
                elif name == WEATHER and place:
                    city = place["name"]
                    params = dict(latitude=place["latitude"], longitude=place["longitude"],
                        wind_speed_unit="ms", timezone="auto", forecast_days=1, current_weather=True)
                else:
                    raise RuntimeError()
                stage = "MCP"
                item = dict(tool=name, city=city, ok=False, params=params)
                log.append(item)
                raw = mcp.call(name, params)
                if name == GEO:
                    if not raw.get("results"):
                        return dict(answer="Город не найден. Проверьте название.", log=log)
                    place = result = raw["results"][0]
                    weather = None
                else:
                    weather = raw["current_weather"]
                    if not isinstance(weather["temperature"], (float,int)):
                        raise RuntimeError()
                    result = dict(current_weather=weather)
                item.update(ok=True, result=result)
                messages.append(dict(role="tool", tool_call_id=call["id"],
                                     content=json.dumps(result, ensure_ascii=False)))
        raise RuntimeError()
    except Exception as exc:
        status = getattr(getattr(exc, "response", None), "status_code", "")
        print(stage, type(exc).__name__, status, flush=True)
        return dict(answer=f"Не удалось получить ответ от {stage} {status}. Попробуйте ещё раз.".replace(" .","."), log=log)
    finally:
        mcp.http.close()
