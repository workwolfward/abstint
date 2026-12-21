// 三目运算 + 条件精化 + SMT：d = |x - y|，d == 0 时提前返回，10 / d 不会除零。
// 区间域推不出 d != 0（它忘了 d 就是那个被比较的变量），交给 SMT 排除。
int main(int x, int y) {
  int d;
  d = x > y ? x - y : y - x;
  if (d == 0) { return 0; }
  return 10 / d;   //@ expect: safe
}
