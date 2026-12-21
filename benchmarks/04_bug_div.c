// x = 1 时 d = x - 1 = 0，10 / d 除零。
int main(int x) {
  int d;
  d = x - 1;
  return 10 / d;     //@ expect: bug
}
