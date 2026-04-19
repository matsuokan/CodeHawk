"""
CodeHawk Perf — ReviewMetrics
Phase 5: 各処理ステップの実行時間・トークン消費を記録する軽量メトリクス

使用方法:
    collector = MetricsCollector(pr_number=42)

    with collector.measure("pass1"):
        result = await self._pass_summary(...)

    with collector.measure("pass2"):
        result = await self._pass_line_review(...)

    metrics = collector.finalize()
    metrics.log()         # INFO ログに出力
    metrics.as_dict()     # 辞書として取得 (APIレスポンス、DB保存用)
"""
from __future__ import annotations

import logging
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from typing import Dict, Generator, Optional

logger = logging.getLogger(__name__)


@dataclass
class ReviewMetrics:
    """
    1回のレビュー実行全体のメトリクス。

    FROZEN ではないが、フィールド追加は後方互換性を保つこと。
    (既存の as_dict() 呼び出しが壊れないよう default を設定する)
    """

    pr_number: int

    # ステップ別実行時間 (ミリ秒)
    config_ms: int = 0
    pr_fetch_ms: int = 0
    issue_ms: int = 0
    analyzer_ms: int = 0
    pass1_ms: int = 0
    pass2_ms: int = 0
    pass3_ms: int = 0
    post_ms: int = 0
    total_ms: int = 0

    # トークン消費
    input_tokens: int = 0
    output_tokens: int = 0

    # キャッシュ・最適化フラグ
    cache_hit: bool = False
    was_incremental: bool = False
    diff_lines_original: int = 0
    diff_lines_filtered: int = 0

    # エラー情報
    error: Optional[str] = None

    def log(self) -> None:
        """メトリクスをINFOログに出力する"""
        logger.info(
            "ReviewMetrics | pr=#%d | total=%dms | "
            "config=%dms | fetch=%dms | issues=%dms | analyzer=%dms | "
            "pass1=%dms | pass2=%dms | pass3=%dms | post=%dms | "
            "tokens_in=%d | tokens_out=%d | cache_hit=%s | incremental=%s",
            self.pr_number,
            self.total_ms,
            self.config_ms,
            self.pr_fetch_ms,
            self.issue_ms,
            self.analyzer_ms,
            self.pass1_ms,
            self.pass2_ms,
            self.pass3_ms,
            self.post_ms,
            self.input_tokens,
            self.output_tokens,
            self.cache_hit,
            self.was_incremental,
        )

    def as_dict(self) -> Dict:
        """辞書として返す (APIレスポンス・DB保存に使用)"""
        return asdict(self)

    def add_tokens(self, input_tokens: int, output_tokens: int) -> None:
        """トークン消費を累積する"""
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens


class MetricsCollector:
    """
    レビューパイプライン全体のメトリクスを収集するクラス。

    context manager でステップ別の実行時間を計測する。
    finalize() でまとめて ReviewMetrics を返す。
    """

    # ステップ名と ReviewMetrics フィールドのマッピング
    _STEP_FIELD_MAP: Dict[str, str] = {
        "config":   "config_ms",
        "pr_fetch": "pr_fetch_ms",
        "issues":   "issue_ms",
        "analyzer": "analyzer_ms",
        "pass1":    "pass1_ms",
        "pass2":    "pass2_ms",
        "pass3":    "pass3_ms",
        "post":     "post_ms",
    }

    def __init__(self, pr_number: int) -> None:
        self._pr_number = pr_number
        self._steps: Dict[str, int] = {}
        self._start_time = time.monotonic()
        self._tokens_in = 0
        self._tokens_out = 0
        self._extra: Dict = {}

    @contextmanager
    def measure(self, step: str) -> Generator[None, None, None]:
        """
        ステップの実行時間を計測するコンテキストマネージャー。

        Args:
            step: ステップ名 (config/pr_fetch/issues/analyzer/pass1/pass2/pass3/post)
        """
        t0 = time.monotonic()
        try:
            yield
        finally:
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            self._steps[step] = elapsed_ms
            logger.debug("Step '%s' completed in %dms", step, elapsed_ms)

    def record_tokens(self, input_tokens: int, output_tokens: int) -> None:
        """LLM トークン消費を累積記録する"""
        self._tokens_in += input_tokens
        self._tokens_out += output_tokens

    def set_extra(self, **kwargs) -> None:
        """その他のメタデータを設定する (cache_hit, was_incremental, diff_lines etc.)"""
        self._extra.update(kwargs)

    def finalize(self) -> ReviewMetrics:
        """
        計測結果をまとめて ReviewMetrics を返す。
        total_ms は finalize() 呼び出し時点までの経過時間を使用する。
        """
        total_ms = int((time.monotonic() - self._start_time) * 1000)

        metrics = ReviewMetrics(
            pr_number=self._pr_number,
            total_ms=total_ms,
            input_tokens=self._tokens_in,
            output_tokens=self._tokens_out,
        )

        # ステップ別実行時間を設定
        for step, ms in self._steps.items():
            field_name = self._STEP_FIELD_MAP.get(step)
            if field_name and hasattr(metrics, field_name):
                setattr(metrics, field_name, ms)
            else:
                logger.debug("Unknown step '%s', skipping metric field", step)

        # extra フィールドを設定
        for key, value in self._extra.items():
            if hasattr(metrics, key):
                setattr(metrics, key, value)

        return metrics
