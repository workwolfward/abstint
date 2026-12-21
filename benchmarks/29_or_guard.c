// || 短路：x == 0 时第一个条件为真，10 / x 不再求值；否则 x != 0。
// 区间域无法收紧 "x == 5 为假"，SMT 给除零检查挂上 guard 后排除。
int main(int x) {
  if (x == 0 || 10 / x > 1) {   //@ expect: safe
    return 1;
  }
  return 0;
}
