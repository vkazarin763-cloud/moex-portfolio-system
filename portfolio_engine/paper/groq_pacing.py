"""Local, bounded pacing for primary Groq requests in one paper cycle."""
import re
import time

def seconds(value):
    """Groq reset durations such as 53.4s, 24m, 3h36m0s or Retry-After seconds."""
    try:
        n=float(value)
        return n if 0<=n<86400*365 else None
    except (TypeError,ValueError):
        pass
    if not isinstance(value,str):
        return None
    units={"h":3600,"m":60,"s":1,"ms":.001}
    parts=re.findall(r"(\d+(?:\.\d+)?)(ms|h|m|s)",value)
    if "".join(a+b for a,b in parts)!=value or not parts:
        return None
    return sum(float(a)*units[b] for a,b in parts)

class GroqPacer:
    def __init__(self,deadline,*,clock=time.monotonic,sleep=time.sleep):
        self.deadline=deadline
        self.clock=clock
        self.sleep=sleep
        self.not_before=0
        self.started=None
        self.waited=0
        self.requests=0
        self.rate_limits=0
        self.blocked_reason=None
        self.consecutive_unknown=0

    def before(self):
        if self.blocked_reason:
            return False
        delay=max(0,self.not_before-self.clock())
        # Leave room for the HTTP timeout; do not sleep beyond the analysis budget.
        if self.clock()+delay+75>self.deadline:
            return False
        if delay:
            print("GROQ PACE WAIT",round(delay,2))
            self.sleep(delay)
            self.waited+=delay
        self.started=self.clock()
        self.requests+=1
        self.not_before=self.started+30 # conservative fallback if no response headers
        return True

    def observe(self,status,headers):
        h={k.lower():v for k,v in headers.items()}
        now=self.clock()
        token_reset=seconds(h.get("x-ratelimit-reset-tokens"))
        request_reset=seconds(h.get("x-ratelimit-reset-requests"))
        retry=seconds(h.get("retry-after"))
        def integer(key):
            try: return int(h[key])
            except (TypeError,ValueError,KeyError): return None
        tokens=integer("x-ratelimit-remaining-tokens")
        requests_left=integer("x-ratelimit-remaining-requests")
        # A typical batch has ~1-4k input tokens plus up to 1100 output.
        # This is a conservative threshold, not a tokenizer or a quota guarantee.
        self.not_before=max(self.not_before,(self.started if self.started is not None else now)+22)
        if tokens is not None and tokens<4500:
            self.not_before=max(self.not_before,now+(token_reset if token_reset is not None else 60)+1)
        if requests_left is not None and requests_left<=0:
            self.not_before=max(self.not_before,now+(request_reset if request_reset is not None else 60)+1)
        if status==200:
            self.consecutive_unknown=0
        if status==429:
            self.rate_limits+=1
            self.not_before=max(self.not_before,now+max(2,retry or 0,token_reset or 0)+1)

    def reject(self,reason,retry_in=None):
        if reason in ("TPD","RPD","local_daily_budget","provider_daily_limit_this_run","local_accounting_unavailable"):
            self.blocked_reason=reason
            return
        if reason=="request_too_large":
            return
        retry=seconds(retry_in)
        if retry is not None:
            self.not_before=max(self.not_before,self.clock()+retry+1)
        if reason=="unknown":
            self.consecutive_unknown+=1
            if self.consecutive_unknown>=3:
                self.blocked_reason="repeated_unknown_429"
        else:
            self.consecutive_unknown=0

    def summary(self):
        return dict(requests=self.requests,rate_limits=self.rate_limits,wait_seconds=round(self.waited,2),
                    blocked_reason=self.blocked_reason)
