// x*x + 1 恒为正，除数不可能为 0；区间乘法把它放大成 [-inf, +inf]。
int main(int x) {
  int y;
  y = x * x + 1;
  return 100 / y;    //@ expect: safe
}
