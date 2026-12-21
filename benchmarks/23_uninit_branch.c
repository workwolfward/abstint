// x 只在 y > 0 的分支里赋值，y <= 0 时读到未初始化的 x。
int main(int y) {
  int x;
  if (y > 0) {
    x = 1;
  }
  return x;         //@ expect: bug
}
