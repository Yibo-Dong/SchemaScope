from formulas import register_formula
from formulas.expressions.uniter_functions.base_function import FUninterpretedFunction


@register_formula('json_scalar')
class FJsonScalar(FUninterpretedFunction):
    def __init__(self, func_name, *params):
        super(FJsonScalar, self).__init__(operands=[str(func_name).upper(), *params])
