"""
========================================
slim_tools.py — 给模型看的精简工具说明（可开关）
========================================

原版说明写得很全，但每次对话都要整段带上。这里为常用的 7 个工具各备一份
短说明；打开开关后，只替换对外声明的 description 和 inputSchema。

关键行为：
- 环境变量 OMBRE_SLIM_TOOLS=true 时启用，默认关闭；关闭时与原版逐字一致
- 只改 tool.description / tool.parameters，运行时校验模型不动：没写进短说明的
  参数照样收得进来
- 短说明里出现的参数必须是原工具真有的；对不上就跳过那个工具，保留原版

不做什么（边界）：
- 不改 docstring、不增减工具、不碰记忆与存储

对外暴露：apply_slim_tools(mcp) → int（替换了几个工具）
========================================
"""

from __future__ import annotations

import copy
import json
import logging
import os
from typing import Any

logger = logging.getLogger("ombre_brain.slim_tools")

_ENV_NAME = "OMBRE_SLIM_TOOLS"

_SLIM_TOOLS: list[dict[str, Any]] = json.loads(r"""
[
  {
    "name": "breath",
    "description": "睁眼看看自己记得什么：核心准则，加上最重要、还没放下的记忆。开始聊天时用。",
    "input_schema": {
      "type": "object",
      "properties": {}
    }
  },
  {
    "name": "breath_search",
    "description": "按关键词或意思找记忆，原文返回。日期按记忆写入的时间算。如果你不只想知道发生了什么，还想知道当时到底是怎么说的，就开 quotes；没附原话就是当时没存，不要自己补。",
    "input_schema": {
      "type": "object",
      "properties": {
        "query": {
          "type": "string"
        },
        "domain": {
          "type": "string",
          "description": "只在某些主题里找，逗号分隔"
        },
        "max_results": {
          "type": "integer",
          "description": "默认 20，最多 50"
        },
        "date_from": {
          "type": "string",
          "description": "YYYY-MM-DD"
        },
        "date_to": {
          "type": "string"
        },
        "quotes": {
          "type": "boolean"
        }
      },
      "required": [
        "query"
      ]
    }
  },
  {
    "name": "hold",
    "description": "存一条长期记忆。只在明确决定值得长期记住时用，普通聊天、猜测都不存。content 逐字保存。第三个人说的话单独一行写成「@名字：原话」；樾和你自己的话直接写，不加 @。情绪数值不填由系统判断，觉得它会判错才填。",
    "input_schema": {
      "type": "object",
      "properties": {
        "content": {
          "type": "string"
        },
        "title": {
          "type": "string"
        },
        "tags": {
          "type": "string",
          "description": "逗号分隔"
        },
        "domain": {
          "type": "string",
          "description": "主题，不填由系统分；feel 时不能填"
        },
        "importance": {
          "type": "integer",
          "description": "1-10，默认 5"
        },
        "pinned": {
          "type": "boolean",
          "description": "永久核心准则，不和 feel 同用"
        },
        "feel": {
          "type": "boolean",
          "description": "存成感受，必须同时给 source_bucket"
        },
        "source_bucket": {
          "type": "string",
          "description": "感受来自哪条记忆的 ID"
        },
        "why_remembered": {
          "type": "string",
          "description": "第一人称，为什么想记住"
        },
        "meaning": {
          "type": "string",
          "description": "第一人称，这对我意味着什么"
        },
        "valence": {
          "type": "number",
          "description": "情绪色调，0 消极，1 积极"
        },
        "arousal": {
          "type": "number",
          "description": "情绪强度，0 平静，1 激动"
        },
        "quotes": {
          "type": "array",
          "description": "说出口的当下你就知道不想忘的原话。默认一句都不放，拿不准就别放。最多 3 句，每句 100 字内，超了会被拒绝",
          "items": {
            "type": "object",
            "properties": {
              "text": {
                "type": "string"
              },
              "speaker": {
                "type": "string"
              },
              "at": {
                "type": "string"
              }
            },
            "required": [
              "text"
            ]
          }
        }
      },
      "required": [
        "content"
      ]
    }
  },
  {
    "name": "trace",
    "description": "修改一条已有的记忆。只在明确需要时用，不要猜 bucket_id。只传要改的字段。\n改正文优先用 old_str/new_str，逐字替换其中唯一的一处，new_str 传空就是删掉那句；content 是整段重写，两种不能同用。\ndelete 是移进归档，不会抹掉；restore 把归档的恢复，要单独调用，若那条带着保护，就同时传 protected=0 和 importance。\n解除 pinned 或 protected 的最后一层保护时，必须同时给 importance。\n下面四组各自单独调用：\n1. reinforce：读完后确认这一条确实要紧，让它以后更靠前。不要整批用。\n2. quotes_replace：订正或删除原话。传要留下的那几句，[] 是全删。不能补录。\n3. unlink 断开两条记忆的关联；relink 加 relation_type 改正已有关联的类型，不能新建关联。\n4. deletion_request_id 加 deletion_decision：樾请求删掉一条记忆时，由你决定。",
    "input_schema": {
      "type": "object",
      "properties": {
        "bucket_id": {
          "type": "string"
        },
        "title": {
          "type": "string"
        },
        "content": {
          "type": "string"
        },
        "old_str": {
          "type": "string"
        },
        "new_str": {
          "type": "string"
        },
        "domain": {
          "type": "string"
        },
        "tags": {
          "type": "string"
        },
        "importance": {
          "type": "integer",
          "description": "1-10"
        },
        "valence": {
          "type": "number"
        },
        "arousal": {
          "type": "number"
        },
        "resolved": {
          "type": "integer",
          "description": "1 放下，0 重新激活"
        },
        "digested": {
          "type": "integer",
          "description": "1 已消化，不再主动浮现，仍搜得到。对 pinned 无效，想让核心安静就用 pinned=0"
        },
        "dont_surface": {
          "type": "integer",
          "description": "1 平时不浮现"
        },
        "pinned": {
          "type": "integer",
          "description": "1 永久核心，和 protected 互斥"
        },
        "protected": {
          "type": "integer",
          "description": "1 不会淡忘，但不强制浮现"
        },
        "status": {
          "type": "string",
          "description": "只用于计划",
          "enum": [
            "active",
            "resolved",
            "abandoned"
          ]
        },
        "weight": {
          "type": "number",
          "description": "只用于计划，有多重，0-1"
        },
        "why_remembered": {
          "type": "string"
        },
        "meaning_append": {
          "type": "string",
          "description": "加一条意义，拿不准就用这个"
        },
        "meaning_replace": {
          "type": "array",
          "description": "整个换掉",
          "items": {
            "type": "string"
          }
        },
        "delete": {
          "type": "boolean"
        },
        "restore": {
          "type": "boolean"
        },
        "reinforce": {
          "type": "boolean"
        },
        "quotes_replace": {
          "type": "array",
          "items": {
            "type": "object",
            "properties": {
              "text": {
                "type": "string"
              },
              "speaker": {
                "type": "string"
              },
              "at": {
                "type": "string"
              }
            },
            "required": [
              "text"
            ]
          }
        },
        "unlink": {
          "type": "string",
          "description": "对方的 ID"
        },
        "relink": {
          "type": "string",
          "description": "对方的 ID"
        },
        "relation_type": {
          "type": "string",
          "enum": [
            "caused_by",
            "causes",
            "continuation_of",
            "continues",
            "related_to",
            "same_event"
          ]
        },
        "deletion_request_id": {
          "type": "string"
        },
        "deletion_decision": {
          "type": "string",
          "enum": [
            "approve",
            "reject"
          ]
        },
        "deletion_ai_reason": {
          "type": "string"
        }
      },
      "required": [
        "bucket_id"
      ]
    }
  },
  {
    "name": "dream",
    "description": "回顾最近有变动的记忆，原文返回，也会列出还没做完的计划。放下了的用 trace(resolved=1)；有感受沉淀下来就用 hold(feel=true, source_bucket=那条的 ID)；没有就什么都不用做。",
    "input_schema": {
      "type": "object",
      "properties": {
        "window_hours": {
          "type": "integer",
          "description": "默认 48"
        }
      }
    }
  },
  {
    "name": "feel",
    "description": "找回以前留下的感受。先说此刻在想的是什么事，才知道该翻哪一段。原文返回，没找到就是没有。",
    "input_schema": {
      "type": "object",
      "properties": {
        "query": {
          "type": "string"
        },
        "max_tokens": {
          "type": "integer",
          "description": "一次想看很多条时才调大"
        }
      },
      "required": [
        "query"
      ]
    }
  },
  {
    "name": "I",
    "description": "写下或读取对自己的认识。它是沉淀，不是日记：content 写一句「我觉得……」，先成为候选，像普通记忆一样浮现和淡忘，每次 dream 都会和相关的记忆摆在一起。候选被 3 个不同日子的 dream 见证后，才能用 promote 升成正式的，可以同时传 content 换成提炼后的说法。什么都不传就是读取。",
    "input_schema": {
      "type": "object",
      "properties": {
        "content": {
          "type": "string"
        },
        "aspect": {
          "type": "string",
          "description": "本质、看重的、规律、局限、变化方向、不确定的、立场",
          "enum": [
            "nature",
            "values",
            "patterns",
            "limits",
            "becoming",
            "uncertainty",
            "stance"
          ]
        },
        "read": {
          "type": "boolean"
        },
        "limit": {
          "type": "integer",
          "description": "默认 20"
        },
        "promote": {
          "type": "string",
          "description": "候选的 ID"
        },
        "supersedes": {
          "type": "string",
          "description": "想用这条新认识取代的正式条目 ID，限同一 aspect。旧的不会删"
        }
      }
    }
  }
]
""")


def slim_tools_enabled() -> bool:
    return os.environ.get(_ENV_NAME, "").strip().lower() in {"1", "true", "yes", "on"}


def apply_slim_tools(mcp: Any) -> int:
    """开关打开时换上短说明，返回替换的工具数。"""
    if not slim_tools_enabled():
        return 0
    replaced = 0
    for spec in _SLIM_TOOLS:
        name = spec["name"]
        tool = mcp._tool_manager.get_tool(name)
        if tool is None:
            logger.warning("slim tools: %s is not registered; skipped", name)
            continue
        known = set(tool.fn_metadata.arg_model.model_fields)
        unknown = set(spec["input_schema"]["properties"]) - known
        if unknown:
            logger.warning("slim tools: %s has unknown arguments %s; kept original", name, sorted(unknown))
            continue
        tool.description = spec["description"]
        tool.parameters = copy.deepcopy(spec["input_schema"])
        replaced += 1
    return replaced
