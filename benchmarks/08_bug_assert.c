// x = 5 时 y = 0，assert(y != 0) 失败。
int main(int x) {
  int y;
  y = x - 5;
  assert(y != 0);    //@ expect: bug
  return 0;
}
