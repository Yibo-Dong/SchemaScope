from formulas import register_formula
from formulas.expressions.uniter_functions.base_function import FUninterpretedFunction


@register_formula('temporal_extract')
class FTemporalExtract(FUninterpretedFunction):
    def __init__(self, func_name):
        super(FTemporalExtract, self).__init__(operands=[str(func_name).upper()])
