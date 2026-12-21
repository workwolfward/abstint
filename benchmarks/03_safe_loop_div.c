// i 从 1 开始且只在循环内递增，故 10 / i 的除数恒 >= 1。
int main() {
  int i;
  i = 1;
  while (i < 10) {
    10 / i;          //@ expect: safe
    i = i + 1;
  }
  return 0;
}
